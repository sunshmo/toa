"""Regression tests for Toa core dispatch and stream handling."""

import base64
import contextlib
import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from toa import FetchError, InputInfo, InputTooLargeError, OutputInfo, Toa, ToaError
from toa._error import ConversionFailedError
from toa.utils import URIHelper, looks_like_path


@pytest.fixture()
def toa() -> Toa:
    return Toa()


def _names(converters):
    return [type(c).__name__ for c in converters]


# ---------------------------------------------------------------------------
# get_converters
# ---------------------------------------------------------------------------


def test_get_converters_extension_wins_over_mime(toa):
    result = toa.get_converters(
        InputInfo(extension=".json", mime_type="text/plain")
    )
    # Extension match first, MIME match kept as fallback, deduplicated.
    assert _names(result) == ["JsonConverter", "TextConverter"]


def test_get_converters_mime_only(toa):
    result = toa.get_converters(InputInfo(mime_type="text/plain"))
    assert _names(result) == ["TextConverter"]


def test_get_converters_case_and_missing_dot_normalized(toa):
    result = toa.get_converters(InputInfo(extension="JSON"))
    assert _names(result) == ["JsonConverter"]


def test_get_converters_empty_info(toa):
    assert toa.get_converters(InputInfo()) == []


def test_fallback_converter_used_when_first_fails(toa):
    # .json fails to parse as JSON; the MIME-matched TextConverter must
    # be tried next instead of giving up after the first converter.
    result = toa.convert(
        io.BytesIO(b"just some plain text"),
        InputInfo(extension=".json", mime_type="text/plain"),
    )
    assert "just some plain text" in result.content


# ---------------------------------------------------------------------------
# disable_converters
# ---------------------------------------------------------------------------


def test_disable_converters_adjacent(toa):
    toa.add_converter(type(toa._converters[0])())  # no-op duplicate guard sanity
    before = len(toa._converters)
    toa.disable_converters(["TextConverter", "CsvConverter", "JsonConverter"])
    remaining = set(_names(toa._converters))
    assert len(toa._converters) == before - 3
    assert not ({"TextConverter", "CsvConverter", "JsonConverter"} & remaining)


# ---------------------------------------------------------------------------
# OutputInfo propagation / rendering
# ---------------------------------------------------------------------------


def test_binary_stream_honors_output_info(toa):
    result = toa.convert(
        io.BytesIO(b"# Title"),
        InputInfo(extension=".md"),
        output_info=OutputInfo(wrapper="default"),
    )
    assert result.content.startswith("<!DOCTYPE html>")
    assert "<h1>Title</h1>" in result.content


def test_default_wrapper_without_mermaid_has_no_none(toa):
    result = toa.convert("hello", output_info=OutputInfo(wrapper="default"))
    body = result.content.split("<body>")[1].split("</body>")[0]
    assert "None" not in body
    assert "<p>hello</p>" in body


def test_wrapper_none_applies_mermaid_transform(toa):
    md = "```mermaid\ngraph TD; A-->B;\n```"
    result = toa.convert(
        io.BytesIO(md.encode()),
        InputInfo(extension=".md"),
        output_info=OutputInfo(mermaid=True),
    )
    assert '<div class="mermaid">' in result.content
    assert "mermaid.min.js" in result.content


def test_private_wrapper_name_rejected(toa):
    with pytest.raises(ConversionFailedError):
        toa.convert(
            io.BytesIO(b"# hi"),
            InputInfo(extension=".md"),
            output_info=OutputInfo(wrapper="__class__"),
        )


def test_failure_does_not_pollute_stdout(toa, capsys):
    with pytest.raises(ConversionFailedError):
        toa.convert(io.BytesIO(b"{not json"), InputInfo(extension=".json"))
    assert capsys.readouterr().out == ""


# ---------------------------------------------------------------------------
# String / path / data URI classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# hi <script>alert(1)</script>", False),
        ("hello <b>world</b>", False),
        ("a/b/c some text", False),
        ("report.pdf", True),
        ("data/report.pdf", True),
        ("/tmp/report.pdf", True),
    ],
)
def test_looks_like_path(text, expected):
    assert looks_like_path(text) is expected


def test_string_with_slashes_converted_as_text(toa):
    result = toa.convert("# Title\n\nsome <b>bold</b> text / more")
    assert "<h1>Title</h1>" in result.content


def test_missing_pdf_path_still_treated_as_file(toa):
    with pytest.raises(FileNotFoundError):
        toa.convert("definitely_missing_file_12345.pdf")


def test_file_uri_converted(toa, tmp_path):
    target = tmp_path / "note.md"
    target.write_text("# From file URI", encoding="utf-8")
    result = toa.convert(f"file://{target}")
    assert "<h1>From file URI</h1>" in result.content


def test_data_uri_converted(toa):
    payload = base64.b64encode(b"# Data URI").decode()
    result = toa.convert(f"data:text/markdown;base64,{payload}")
    assert "<h1>Data URI</h1>" in result.content


# ---------------------------------------------------------------------------
# Non-seekable streams
# ---------------------------------------------------------------------------


class NonSeekable(io.RawIOBase):
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def seekable(self) -> bool:
        return False


def test_non_seekable_stream_converted(toa):
    result = toa.convert(
        NonSeekable(b"# Streamed"), InputInfo(extension=".md")
    )
    assert "<h1>Streamed</h1>" in result.content


# ---------------------------------------------------------------------------
# WS / FTP transports drain the whole stream
# ---------------------------------------------------------------------------


class FakeTransport:
    """Chunked fake transport: each read returns at most `size` bytes."""

    payload = b""
    last_kwargs: dict = {}

    def __init__(self, uri, **kwargs):
        type(self).last_kwargs = kwargs
        self._pos = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size: int = -1) -> bytes:
        if self._pos >= len(self.payload):
            return b""
        if size is None or size < 0:
            size = len(self.payload) - self._pos
        chunk = self.payload[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk


def test_ws_stream_reads_beyond_4k(toa, monkeypatch):
    payload = ("# Heading\n\n" + "word " * 4000).encode()
    assert len(payload) > 4096
    FakeTransport.payload = payload
    monkeypatch.setattr("toa._toa.WebSocketStreamWrapper", FakeTransport)

    result = toa.convert_ws_stream(
        "ws://example.invalid/ws",
        InputInfo(extension=".md"),
        timeout=7,
    )
    assert "<h1>Heading</h1>" in result.content
    assert result.content.count("word") >= 4000
    # Transport kwargs are forwarded to the wrapper, not the converter.
    assert FakeTransport.last_kwargs.get("timeout") == 7
    assert "init_message" in FakeTransport.last_kwargs


def test_ftp_stream_reads_beyond_4k(toa, monkeypatch):
    payload = ("# Heading\n\n" + "word " * 4000).encode()
    FakeTransport.payload = payload
    monkeypatch.setattr("toa._toa.FTPStreamWrapper", FakeTransport)

    result = toa.convert_ftp_stream(
        "ftp://example.invalid/readme.md",
        InputInfo(extension=".md"),
        username="alice",
        timeout=9,
    )
    assert "<h1>Heading</h1>" in result.content
    assert result.content.count("word") >= 4000
    assert FakeTransport.last_kwargs.get("username") == "alice"
    assert FakeTransport.last_kwargs.get("timeout") == 9


# ---------------------------------------------------------------------------
# HTTP transport (real local server)
# ---------------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence test output
        pass

    def do_GET(self):
        if self.path == "/missing":
            self.send_error(404)
            return
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/doc.md")
            self.end_headers()
            return
        body = b"# From HTTP"
        self.send_response(200)
        self.send_header("Content-Type", "text/markdown; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def http_base():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_http_stream_converted(toa, http_base):
    result = toa.convert(f"{http_base}/doc.md")
    assert "<h1>From HTTP</h1>" in result.content


def test_http_redirect_followed(toa, http_base):
    result = toa.convert(f"{http_base}/redirect")
    assert "<h1>From HTTP</h1>" in result.content


def test_http_404_raises_fetch_error(toa, http_base):
    with pytest.raises(FetchError):
        toa.convert(f"{http_base}/missing")
    # Library errors share one catchable base class.
    assert issubclass(FetchError, ToaError)


def test_converter_equality_by_class_and_suffixes():
    from toa.converters._text import TextConverter

    a, b = TextConverter(), TextConverter()
    assert a == b
    assert hash(a) == hash(b)
    assert a != object()


def test_uri_classification():
    assert URIHelper.is_http("https://example.org/a.md")
    assert URIHelper.is_local("report.pdf")
    assert URIHelper.is_data_uri("data:text/plain,hi")
    assert not URIHelper.is_local("# just a heading with / slash")


@contextlib.contextmanager
def _ws_server(handler):
    """Run a websockets server on an ephemeral port in a thread."""
    import asyncio

    from websockets.asyncio.server import serve

    loop = asyncio.new_event_loop()
    holder: dict = {}

    def run_server():
        asyncio.set_event_loop(loop)

        async def start():
            holder["server"] = await serve(handler, "127.0.0.1", 0)

        loop.run_until_complete(start())
        loop.run_forever()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    for _ in range(100):
        if "server" in holder:
            break
        threading.Event().wait(0.05)
    assert "server" in holder, "websocket test server did not start"
    port = holder["server"].sockets[0].getsockname()[1]
    try:
        yield f"ws://127.0.0.1:{port}/"
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)


def test_websocket_real_server_slow_chunks_not_truncated():
    """Chunks arriving after >1s idle gaps must not truncate the stream."""
    pytest.importorskip("websockets")
    import asyncio

    from websockets.asyncio.server import serve

    async def handler(ws):
        await ws.recv()  # init message from Toa.convert_ws_stream
        await ws.send(b"# Slow")
        await asyncio.sleep(1.5)  # longer than the old 1s idle timeout
        await ws.send(b"\n\nbody")
        await ws.send(b"__END__")
        await ws.close()

    loop = asyncio.new_event_loop()
    holder: dict = {}

    def run_server():
        asyncio.set_event_loop(loop)

        async def start():
            holder["server"] = await serve(handler, "127.0.0.1", 0)

        loop.run_until_complete(start())
        loop.run_forever()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    for _ in range(100):
        if "server" in holder:
            break
        threading.Event().wait(0.05)
    assert "server" in holder, "websocket test server did not start"
    port = holder["server"].sockets[0].getsockname()[1]

    try:
        result = Toa().convert_ws_stream(
            f"ws://127.0.0.1:{port}/", InputInfo(extension=".md")
        )
        assert "<h1>Slow</h1>" in result.content
        assert "body" in result.content
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)


# ---------------------------------------------------------------------------
# aconvert (native async API)
# ---------------------------------------------------------------------------


def test_aconvert_string_binary_and_gather(toa):
    import asyncio

    async def run():
        single = await toa.aconvert("# Async")
        binary = await toa.aconvert(
            io.BytesIO(b"# Bin"),
            InputInfo(extension=".md"),
            output_info=OutputInfo(wrapper="default"),
        )
        pair = await asyncio.gather(toa.aconvert("one"), toa.aconvert("# two"))
        return single, binary, pair

    single, binary, pair = asyncio.run(run())
    assert "<h1>Async</h1>" in single.content
    assert binary.content.startswith("<!DOCTYPE html>")
    assert "<p>one</p>" in pair[0].content
    assert "<h1>two</h1>" in pair[1].content


def test_aconvert_http_and_redirect(toa, http_base):
    import asyncio

    async def run():
        direct = await toa.aconvert(f"{http_base}/doc.md")
        redirected = await toa.aconvert(f"{http_base}/redirect")
        return direct, redirected

    direct, redirected = asyncio.run(run())
    assert "<h1>From HTTP</h1>" in direct.content
    assert "<h1>From HTTP</h1>" in redirected.content


def test_aconvert_http_404_raises_fetch_error(toa, http_base):
    import asyncio

    with pytest.raises(FetchError):
        asyncio.run(toa.aconvert(f"{http_base}/missing"))


def test_aconvert_ftp_fake_transport(toa, monkeypatch):
    import asyncio

    FakeTransport.payload = b"# Via FTP async"
    monkeypatch.setattr("toa._toa.FTPStreamWrapper", FakeTransport)
    result = asyncio.run(
        toa.aconvert(
            "ftp://example.invalid/readme.md", InputInfo(extension=".md")
        )
    )
    assert "<h1>Via FTP async</h1>" in result.content


def test_aconvert_ws_real_server():
    pytest.importorskip("websockets")
    import asyncio

    async def handler(ws):
        await ws.recv()  # init message
        await ws.send(b"# Async WS")
        await asyncio.sleep(1.2)
        await ws.send(b"\n\nstreamed body")
        await ws.send(b"__END__")
        await ws.close()

    with _ws_server(handler) as uri:
        result = asyncio.run(
            Toa().aconvert_ws_stream(uri, InputInfo(extension=".md"))
        )
    assert "<h1>Async WS</h1>" in result.content
    assert "streamed body" in result.content


# ---------------------------------------------------------------------------
# max_bytes input size limit
# ---------------------------------------------------------------------------


def test_max_bytes_rejects_oversized_binary_stream():
    with pytest.raises(InputTooLargeError):
        Toa(max_bytes=5).convert(
            io.BytesIO(b"#123456"), InputInfo(extension=".md")
        )


def test_max_bytes_allows_at_limit():
    result = Toa(max_bytes=6).convert(
        io.BytesIO(b"# 1234"), InputInfo(extension=".md")
    )
    assert "<h1>1234</h1>" in result.content


def test_max_bytes_rejects_non_seekable_stream_early():
    with pytest.raises(InputTooLargeError):
        Toa(max_bytes=5).convert(
            NonSeekable(b"x" * 100), InputInfo(extension=".md")
        )


def test_max_bytes_rejects_oversized_local_file(tmp_path):
    target = tmp_path / "big.md"
    target.write_text("# " + "x" * 100, encoding="utf-8")
    with pytest.raises(InputTooLargeError):
        Toa(max_bytes=10).convert(str(target))


def test_max_bytes_rejects_oversized_http_body(http_base):
    with pytest.raises(InputTooLargeError):
        Toa(max_bytes=5).convert(f"{http_base}/doc.md")


def test_max_bytes_async_ws_rejected():
    pytest.importorskip("websockets")
    import asyncio

    async def handler(ws):
        await ws.recv()
        await ws.send(b"# " + b"x" * 50)
        await ws.send(b"__END__")
        await ws.close()

    with _ws_server(handler) as uri:
        with pytest.raises(InputTooLargeError):
            asyncio.run(
                Toa(max_bytes=5).aconvert_ws_stream(
                    uri, InputInfo(extension=".md")
                )
            )


def test_max_bytes_negative_rejected():
    with pytest.raises(ValueError):
        Toa(max_bytes=-1)


def test_max_bytes_unlimited_by_default():
    result = Toa().convert(io.BytesIO(b"# " + b"x" * 1000), InputInfo(extension=".md"))
    assert "x" in result.content
