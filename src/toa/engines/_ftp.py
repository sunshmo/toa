import ftplib
import io
import logging
from urllib.parse import urlparse

from .._error import FetchError

logger = logging.getLogger(__name__)


class FTPStreamWrapper(io.RawIOBase):
    def __init__(self, uri: str, **kwargs):
        self.uri = uri
        self.kwargs = kwargs
        self.ftp = None
        self._closed = False
        self._position = 0
        self._total_size = None
        self._buffer = b""
        self._buffer_pos = 0

        # Parse URI (forward kwargs so username/password/passive/timeout
        # overrides are not silently ignored)
        self._parse_uri(uri, **kwargs)

        # Establish connection
        self._connect()

        # Get file size
        self._get_file_size()

    def _parse_uri(self, uri: str, **kwargs):
        """Parsing FTP URIs"""
        parsed = urlparse(uri)

        # Parse authentication information
        self.host = parsed.hostname
        self.port = parsed.port or 21
        self.username = parsed.username or kwargs.get("username", "anonymous")
        self.password = parsed.password or kwargs.get("password", "")
        self.path = parsed.path

        if not self.path or self.path == "/":
            raise ValueError("No file path specified in FTP URI")

        # Should use passive mode
        self.passive = kwargs.get("passive", True)

        self.timeout = kwargs.get("timeout", 30)

    def _connect(self):
        """Establish FTP connection"""
        self.ftp = ftplib.FTP()
        self.ftp.connect(self.host, self.port, self.timeout)
        self.ftp.login(self.username, self.password)

        # Set passive mode
        if self.passive:
            self.ftp.set_pasv(True)
        else:
            self.ftp.set_pasv(False)

        # Set to binary transfer mode
        self.ftp.voidcmd("TYPE I")

    def _get_file_size(self):
        try:
            # Use the SIZE command to get the file size.
            self._total_size = self.ftp.size(self.path)
        except Exception as e:
            logger.warning("Error getting file size: %s", e)
            self._total_size = None

    def read(self, size: int = -1) -> bytes:
        if self._closed:
            raise ValueError("I/O operation on closed stream")

        # If there is data in the buffer, read from the buffer first.
        if self._buffer and self._buffer_pos < len(self._buffer):
            remaining = len(self._buffer) - self._buffer_pos
            if size == -1 or size >= remaining:
                data = self._buffer[self._buffer_pos :]
                self._buffer = b""
                self._buffer_pos = 0
                self._position += len(data)
                return data
            else:
                data = self._buffer[self._buffer_pos : self._buffer_pos + size]
                self._buffer_pos += size
                self._position += len(data)
                return data

        # clear buffer
        self._buffer = b""
        self._buffer_pos = 0

        if size == -1:
            # Read all content
            data = self._download_all()
            self._position += len(data)
            return data
        else:
            # Read the specified size
            data = self._download_chunk(size)
            self._position += len(data)
            return data

    def _download_all(self) -> bytes:
        """Download the entire file to memory"""
        if self.ftp is None:
            raise RuntimeError("FTP client is not connected or initialized.")

        data = []

        def callback(chunk):
            data.append(chunk)

        self.ftp.retrbinary(f"RETR {self.path}", callback)
        return b"".join(data)

    def _download_chunk(self, size: int) -> bytes:
        """
        Download data blocks of a specified size.

        Achieve resume download from where interrupted by configuring the REST command.
        """
        if self.ftp is None:
            raise RuntimeError("FTP client is not connected or initialized.")

        data = io.BytesIO()

        def callback(chunk):
            data.write(chunk)
            # Stop downloading if the required size has been reached.
            if data.tell() >= size:
                raise StopIteration

        try:
            # Set starting position
            if self._position > 0:
                self._rest(self._position)

            # Download data
            self.ftp.retrbinary(f"RETR {self.path}", callback)
        except StopIteration:
            # Aborted mid-transfer after enough bytes: retrbinary never
            # read the final 2xx/4xx reply, leaving the control channel
            # desynchronized for the next command. Consume it (the peer
            # replies once it notices the data connection closed).
            try:
                self.ftp.voidresp()
            except Exception:
                pass
        except Exception as e:
            raise FetchError(f"FTP download failed: {e}") from e

        return data.getvalue()[:size]

    def seek(self, offset: int, whence: int = 0) -> int:
        """
        Reposition the stream

        Requires server support for REST commands.
        """
        if whence == 0:  # SEEK_SET
            new_pos = offset
        elif whence == 1:  # SEEK_CUR
            new_pos = self._position + offset
        elif whence == 2:  # SEEK_END
            if self._total_size is None:
                raise io.UnsupportedOperation("Cannot seek from end without file size")
            new_pos = self._total_size + offset
        else:
            raise ValueError(f"Invalid whence: {whence}")

        if new_pos < 0:
            raise ValueError("Negative seek position")

        # Test server support REST (350 reply; see _rest)
        try:
            if self.ftp is None:
                raise RuntimeError("FTP client is not connected or initialized.")

            self._rest(new_pos)
            self._position = new_pos
            # Clear buffer
            self._buffer = b""
            self._buffer_pos = 0
            return self._position
        except Exception as e:
            raise io.UnsupportedOperation(
                f"FTP server does not support REST command. Error from {e}"
            ) from e

    def tell(self) -> int:
        return self._position

    def readable(self) -> bool:
        return not self._closed

    def writable(self) -> bool:
        return False

    def _rest(self, position: int) -> str:
        """Send REST and return the reply.

        A successful REST is answered with 350, which ``ftplib``
        ``voidcmd`` (2xx-only, via ``voidresp``) misclassifies as an
        error — use ``sendcmd`` (accepts 1xx/2xx/3xx) instead.
        """
        if self.ftp is None:
            raise RuntimeError("FTP client is not connected or initialized.")
        return self.ftp.sendcmd(f"REST {position}")

    def seekable(self) -> bool:
        """Check if seek is supported (requires server REST support)."""
        try:
            self._rest(0)
            return True
        except ftplib.Error as e:
            logger.debug("FTP server does not support REST command: %s", e)
            return False

    def close(self) -> None:
        if not self._closed:
            if self.ftp:
                try:
                    self.ftp.quit()
                except ftplib.error_perm:
                    self.ftp.close()
            self._closed = True

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


"""
# Anonymous FTP
(
    "ftp://ftp.example.com/pub/file.txt",
    Path("./output.txt")
)

# Authenticated FTP
(
    "ftp://user:password@example.com/private/file.pdf",
    Path("./output.pdf")
)

# Use passive mode
(
    "ftp://example.com/file.zip",
    Path("./output.zip"),
    passive=True,
    timeout=60
)

# FTPS (Implicit SSL)
(
    "ftps://example.com/secure/file.dat",
    Path("./output.dat")
)
"""
