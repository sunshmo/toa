import asyncio
import io
import logging
import queue
import threading

import websockets
from websockets.exceptions import ConnectionClosed, WebSocketException

from .._error import FetchError

logger = logging.getLogger(__name__)


class WebSocketStreamWrapper(io.RawIOBase):
    """WebSocket stream wrapper based on the websockets library"""

    def __init__(self, uri: str, **kwargs):
        self.uri = uri
        self.kwargs = kwargs

        # Required properties of the synchronization adapter
        self._loop = None
        self._ws = None
        self._closed = False
        self._buffer = b""
        self._buffer_pos = 0
        self._message_queue: queue.Queue = queue.Queue()

        # Asynchronous tasks
        self._receive_task = None
        self._background_thread = None
        self._stop_receiving = False
        # Set when the peer closed, sent __END__, or receiving stopped.
        # read() blocks until this is set (standard stream semantics)
        # instead of returning partial data after an arbitrary idle gap.
        self._ended = False

        # Connect and start receiving
        self._connect()
        self._start_background_loop()

    def _connect(self):
        """Establish a WebSocket connection in the event loop."""
        # Create a new event loop (for background threads).
        self._loop = asyncio.new_event_loop()

        async def connect_ws():
            timeout = self.kwargs.get("timeout", 10)
            subprotocols = self.kwargs.get("subprotocols")

            # Establish connection (open_timeout bounds the handshake;
            # run_until_complete below either sets _ws or raises)
            self._ws = await websockets.connect(
                self.uri,
                subprotocols=subprotocols,
                close_timeout=5,  # shutdown timeout
                open_timeout=timeout,
            )

            # Send initialization message
            init_message = self.kwargs.get("init_message")
            if init_message:
                if isinstance(init_message, dict):
                    import json

                    init_message = json.dumps(init_message)
                await self._ws.send(init_message)

        # Run the connection in the event loop
        self._loop.run_until_complete(connect_ws())

        if self._ws is None:
            raise ConnectionError(f"Failed to connect to {self.uri}")

    def _start_background_loop(self):
        """Start the event loop in a background thread"""

        def run_loop():
            asyncio.set_event_loop(self._loop)
            self._loop.run_forever()

        self._background_thread = threading.Thread(target=run_loop, daemon=True)
        self._background_thread.start()

        # Start receiving task
        self._start_receiving()

    def _start_receiving(self):
        """Start background task receiving"""

        async def receive_messages():
            while not self._stop_receiving:
                try:
                    # Set a receive timeout to check the stop flag.
                    message = await asyncio.wait_for(self._ws.recv(), timeout=0.1)

                    if message:
                        # Convert to bytes
                        if isinstance(message, str):
                            message = message.encode("utf-8")

                        # Check closing tag
                        if message == b"__END__":
                            break

                        self._message_queue.put(message)

                except TimeoutError:
                    continue
                except ConnectionClosed:
                    break
                except Exception as e:
                    logger.warning("WebSocket receive error: %s", e)
                    break

            # Send end tag and mark EOF for blocked readers.
            self._ended = True
            self._message_queue.put(None)

        # The receiving task runs in a background event loop.
        self._receive_task = asyncio.run_coroutine_threadsafe(
            receive_messages(), self._loop
        )

    def read(self, size: int = -1) -> bytes:
        """read data"""
        if self._closed:
            raise ValueError("I/O operation on closed stream")

        # Read from the buffer first
        if self._buffer and self._buffer_pos < len(self._buffer):
            remaining = len(self._buffer) - self._buffer_pos
            if size == -1 or size >= remaining:
                data = self._buffer[self._buffer_pos :]
                self._buffer = b""
                self._buffer_pos = 0
                return data
            else:
                data = self._buffer[self._buffer_pos : self._buffer_pos + size]
                self._buffer_pos += size
                return data

        if size == -1:
            # Read until EOF (peer close / __END__), however long the
            # gaps between messages are.
            chunks = []
            while True:
                try:
                    message = self._message_queue.get(timeout=0.5)
                except queue.Empty:
                    if self._ended or self._closed:
                        break
                    continue
                if message is None:
                    break
                chunks.append(message)
            return b"".join(chunks)
        else:
            # Read until `size` bytes or EOF.
            data = b""
            while len(data) < size:
                try:
                    message = self._message_queue.get(timeout=0.5)
                except queue.Empty:
                    if self._ended or self._closed:
                        break
                    continue
                if message is None:
                    break
                data += message

            # cache excess
            if len(data) > size:
                self._buffer = data[size:]
                self._buffer_pos = 0
                data = data[:size]

            return data

    def write(self, data: bytes) -> int:  # type: ignore
        """send data"""
        if not self._ws:
            raise ValueError("WebSocket is not opened")

        if self._closed:
            raise ValueError("I/O operation on closed stream")

        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")

        # Send asynchronously
        async def send_data():
            chunk_size = self.kwargs.get("chunk_size", 65536)
            sent = 0

            for i in range(0, len(data), chunk_size):
                chunk = data[i : i + chunk_size]
                await self._ws.send(chunk)
                sent += len(chunk)

            return sent

        future = asyncio.run_coroutine_threadsafe(send_data(), self._loop)
        return future.result(timeout=self.kwargs.get("timeout", 30))

    def close(self) -> None:
        """close connection"""
        if not self._closed:
            self._stop_receiving = True

            # close WebSocket
            if self._ws and self._loop:

                async def close_ws():
                    try:
                        await self._ws.send(b"__END__")
                        await self._ws.close()
                    except WebSocketException:
                        pass

                asyncio.run_coroutine_threadsafe(close_ws(), self._loop)

            # Waiting for the task to complete
            if self._receive_task:
                try:
                    self._receive_task.result(timeout=5)
                except TimeoutError:
                    pass

            # stop event loop
            if self._loop:
                self._loop.call_soon_threadsafe(self._loop.stop)

            # Wait for background thread
            if self._background_thread and self._background_thread.is_alive():
                self._background_thread.join(timeout=5)

            self._closed = True

    def readable(self) -> bool:
        return not self._closed

    def writable(self) -> bool:
        return not self._closed

    def seekable(self) -> bool:
        return False

    @property
    def closed(self) -> bool:
        return self._closed

    def seek(self, offset: int, whence: int = 0) -> int:
        raise io.UnsupportedOperation("WebSocket doesn't support seek")

    def tell(self) -> int:
        raise io.UnsupportedOperation("WebSocket doesn't support tell")

    def flush(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


async def aget_ws_bytes(uri: str, **kwargs) -> bytes:
    """Receive a whole WebSocket payload natively in async code.

    Protocol-compatible with :class:`WebSocketStreamWrapper`: an
    optional ``init_message`` is sent first, reception ends on the
    ``b"__END__"`` marker or connection close, and ``timeout`` bounds
    the whole exchange.
    """
    timeout = kwargs.get("timeout", 30)
    subprotocols = kwargs.get("subprotocols")

    chunks: list[bytes] = []
    try:
        async with websockets.connect(
            uri,
            subprotocols=subprotocols,
            close_timeout=5,
            open_timeout=min(timeout, 10),
        ) as ws:
            init_message = kwargs.get("init_message")
            if init_message:
                if isinstance(init_message, dict):
                    import json

                    init_message = json.dumps(init_message)
                await ws.send(init_message)

            async with asyncio.timeout(timeout):
                while True:
                    try:
                        message = await ws.recv()
                    except ConnectionClosed:
                        break
                    if isinstance(message, str):
                        message = message.encode("utf-8")
                    if message == b"__END__":
                        break
                    chunks.append(message)
    except TimeoutError as e:
        raise ConnectionError(f"WebSocket receive timed out: {uri}") from e
    except WebSocketException as e:
        raise FetchError(f"WebSocket request failed: {uri}: {e}") from e
    return b"".join(chunks)


"""
with WebSocketStreamWrapper("ws://localhost:8000/ws") as ws:
    # send data
    ws.write(b"Hello WebSocket!")

    # read data
    response = ws.read(1024)
    print(f"Received: {response}")

"""
