"""Protocol-level tests for FTPStreamWrapper against a miniature FTP server."""

import contextlib
import io
import socket
import threading

import pytest

from toa import Toa
from toa.engines import FTPStreamWrapper


class _MiniFTPServer:
    """Just enough FTP (USER/PASS/TYPE/PASV/SIZE/REST/RETR/QUIT) for ftplib."""

    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self._listen = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listen.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listen.bind(("127.0.0.1", 0))
        self._listen.listen(5)
        self.port = self._listen.getsockname()[1]
        self._closed = False
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._closed = True
        try:
            self._listen.close()
        except OSError:
            pass
        self._thread.join(timeout=5)
        return False

    def _serve(self):
        while not self._closed:
            try:
                self._listen.settimeout(0.5)
                conn, _ = self._listen.accept()
            except OSError:  # includes socket timeouts while polling
                continue
            try:
                self._handle(conn)
            except (OSError, ConnectionResetError, BrokenPipeError):
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    @staticmethod
    def _reply(conn, line: str):
        conn.sendall(line.encode() + b"\r\n")

    def _handle(self, conn):
        conn.settimeout(10)
        rfile = conn.makefile("rb")
        self._reply(conn, "220 MiniFTP ready")
        data_listener = None
        rest = 0
        while True:
            line = rfile.readline()
            if not line:
                break
            parts = line.decode("utf-8", "ignore").strip().split(" ", 1)
            cmd = parts[0].upper()
            arg = parts[1] if len(parts) > 1 else ""

            if cmd == "USER":
                self._reply(conn, "331 Password required")
            elif cmd == "PASS":
                self._reply(conn, "230 Logged in")
            elif cmd == "TYPE":
                self._reply(conn, "200 Type set")
            elif cmd == "NOOP":
                self._reply(conn, "200 OK")
            elif cmd == "PASV":
                data_listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                data_listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                data_listener.bind(("127.0.0.1", 0))
                data_listener.listen(1)
                p = data_listener.getsockname()[1]
                self._reply(
                    conn,
                    f"227 Entering Passive Mode (127,0,0,1,{p // 256},{p % 256})",
                )
            elif cmd == "SIZE":
                if arg in self.files:
                    self._reply(conn, f"213 {len(self.files[arg])}")
                else:
                    self._reply(conn, "550 Not found")
            elif cmd == "REST":
                rest = int(arg or 0)
                self._reply(conn, f"350 Restarting at {rest}")
            elif cmd == "RETR":
                if arg not in self.files or data_listener is None:
                    self._reply(conn, "550 Not found")
                    continue
                self._reply(conn, "150 Opening data connection")
                data_listener.settimeout(10)
                data_conn, _ = data_listener.accept()
                try:
                    data_conn.sendall(self.files[arg][rest:])
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Client closed early after enough bytes (chunked reads)
                finally:
                    data_conn.close()
                    data_listener.close()
                    data_listener = None
                rest = 0
                try:
                    self._reply(conn, "226 Transfer complete")
                except OSError:
                    break
            elif cmd == "QUIT":
                self._reply(conn, "221 Bye")
                break
            else:
                self._reply(conn, "502 Unknown command")
        if data_listener is not None:
            data_listener.close()


@contextlib.contextmanager
def _ftp_server(files: dict[str, bytes]):
    with _MiniFTPServer(files) as server:
        yield server


PAYLOAD = b"# FTP Heading\n\n" + b"word " * 3000  # > 8192 bytes, several reads


def test_wrapper_auth_parsing_read_and_seek():
    with _ftp_server({"/readme.md": PAYLOAD}) as server:
        uri = f"ftp://tester:secret@127.0.0.1:{server.port}/readme.md"
        with FTPStreamWrapper(uri, timeout=10) as ftp:
            assert ftp.username == "tester"
            assert ftp.password == "secret"
            assert ftp.seekable()

            first = ftp.read(100)
            assert len(first) == 100
            second = ftp.read(100)
            assert second == PAYLOAD[100:200]

            ftp.seek(0)
            assert ftp.read() == PAYLOAD
            assert ftp.tell() == len(PAYLOAD)

            ftp.seek(-10, io.SEEK_END)
            assert ftp.read() == PAYLOAD[-10:]


def test_wrapper_missing_file_size_unknown():
    with _ftp_server({}) as server:
        uri = f"ftp://127.0.0.1:{server.port}/missing.md"
        with FTPStreamWrapper(uri, timeout=10) as ftp:
            assert ftp._total_size is None
            with pytest.raises(io.UnsupportedOperation):
                ftp.seek(0, io.SEEK_END)


def test_ftp_end_to_end_conversion():
    with _ftp_server({"/doc.md": PAYLOAD}) as server:
        result = Toa().convert(f"ftp://127.0.0.1:{server.port}/doc.md")
    assert "<h1>FTP Heading</h1>" in result.content
    assert result.content.count("word") >= 3000
