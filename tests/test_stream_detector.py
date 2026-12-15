"""Tests for StreamDetector / InputInfo / OutputInfo (utils._stream)."""

import dataclasses
import io

import pytest

from toa._error import StreamDetectionError
from toa.utils import InputInfo, OutputInfo, StreamDetector


class _NonSeekable(io.RawIOBase):
    """Binary stream that cannot seek/tell (like a socket)."""

    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def seekable(self) -> bool:
        return False


class _ExplodingStream(io.RawIOBase):
    def read(self, size: int = -1) -> bytes:
        raise OSError("boom")


# ---------------------------------------------------------------------------
# Dataclass semantics
# ---------------------------------------------------------------------------


def test_input_info_is_empty():
    assert InputInfo().is_empty
    assert not InputInfo(extension=".md").is_empty
    assert not InputInfo(mime_type="text/plain").is_empty
    assert not InputInfo(language="en").is_empty
    assert not InputInfo(is_text=True).is_empty


def test_output_info_is_empty_tracks_core_fields():
    assert OutputInfo().is_empty
    assert not OutputInfo(filename="out.html").is_empty
    assert not OutputInfo(engine="iframe").is_empty
    assert not OutputInfo(wrapper="default").is_empty


def test_infos_are_frozen():
    info = InputInfo(extension=".md")
    with pytest.raises(dataclasses.FrozenInstanceError):
        info.extension = ".txt"


# ---------------------------------------------------------------------------
# Stream kind checks
# ---------------------------------------------------------------------------


def test_is_binary_and_text_stream_checks():
    assert StreamDetector.is_binary_stream(io.BytesIO(b"x"))
    assert StreamDetector.is_binary_stream(_NonSeekable(b"x"))
    assert not StreamDetector.is_binary_stream(io.StringIO("x"))
    assert not StreamDetector.is_binary_stream(io.TextIOWrapper(io.BytesIO(b"x")))
    assert not StreamDetector.is_binary_stream(object())
    assert not StreamDetector.is_binary_stream(42)

    assert StreamDetector.is_text_stream(io.StringIO("x"))
    assert not StreamDetector.is_text_stream(io.BytesIO(b"x"))


def test_is_stream():
    assert StreamDetector.is_stream(io.BytesIO(b""))
    assert not StreamDetector.is_stream(object())


# ---------------------------------------------------------------------------
# Encoding detection
# ---------------------------------------------------------------------------


def test_detect_text_encoding_utf8_and_ascii():
    data = "héllo wörld, plain utf8 text.".encode()  # utf-8 by default
    result = StreamDetector.detect_text_encoding(io.BytesIO(data))
    assert result is not None
    assert data.decode(result) == data.decode("utf-8")


def test_detect_text_encoding_gbk_chinese():
    data = ("这是中文文本用于编码测试。" * 20).encode("gbk")
    result = StreamDetector.detect_text_encoding(io.BytesIO(data))
    assert result is not None
    assert data.decode(result) == data.decode("gbk")


def test_detect_text_encoding_utf16():
    data = "Hello world, this is a utf16 text sample.".encode("utf-16")
    result = StreamDetector.detect_text_encoding(io.BytesIO(data))
    assert result is not None
    assert data.decode(result) == data.decode("utf-16")


def test_detect_text_encoding_non_seekable_returns_none():
    # Sampling would consume the stream irreversibly, so it must refuse.
    assert StreamDetector.detect_text_encoding(_NonSeekable(b"hello")) is None


def test_detect_text_encoding_restores_position():
    stream = io.BytesIO(b"position check text")
    stream.read(3)
    StreamDetector.detect_text_encoding(stream)
    assert stream.tell() == 3


# ---------------------------------------------------------------------------
# get_stream_info with real Magika identification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("payload", "extension", "mime_prefix"),
    [
        (b"# Title\n\nMarkdown body text.\n", ".md", "text/markdown"),
        (b'{"a": 1, "b": [1, 2, 3]}', ".json", "application/json"),
        (b"just some plain english text here.\n", ".txt", "text/plain"),
    ],
)
def test_get_stream_info_text_formats(payload, extension, mime_prefix):
    info = StreamDetector.get_stream_info(io.BytesIO(payload))
    assert info.extension == extension
    assert info.mime_type is not None and info.mime_type.startswith(mime_prefix)
    assert info.is_text is True
    assert info.encoding


def test_get_stream_info_binary_data():
    info = StreamDetector.get_stream_info(io.BytesIO(bytes(range(256)) * 4))
    assert info.is_text is False
    assert info.encoding is None


def test_get_stream_info_empty_stream():
    info = StreamDetector.get_stream_info(io.BytesIO(b""))
    assert info.extension is None
    assert info.is_text is False


def test_get_stream_info_restores_position():
    stream = io.BytesIO(b"# Title\n\nsome markdown text here")
    stream.read(2)
    StreamDetector.get_stream_info(stream)
    # identify + encoding sampling must leave the cursor where it started
    # detection started at offset 2 after our read; Magika works from there.
    assert stream.tell() == 2


def test_get_stream_info_read_error_raises_detection_error():
    with pytest.raises(StreamDetectionError):
        StreamDetector.get_stream_info(_ExplodingStream())


# ---------------------------------------------------------------------------
# ensure_stream_info
# ---------------------------------------------------------------------------


def test_ensure_returns_expected_info_without_touching_stream():
    stream = _NonSeekable(b"payload-bytes")
    expected = InputInfo(extension=".md")
    result = StreamDetector.ensure_stream_info(stream, expected)
    assert result is expected
    # Nothing consumed: the payload is still fully readable.
    assert stream.read() == b"payload-bytes"


def test_ensure_detects_and_restores_cursor():
    payload = b'{"a": 1, "b": [1, 2, 3]}'
    stream = io.BytesIO(payload)
    result = StreamDetector.ensure_stream_info(stream, None)
    assert result.extension == ".json"
    assert result.mime_type == "application/json"
    assert stream.tell() == 0
    assert stream.read() == payload


def test_ensure_empty_expected_info_triggers_detection():
    stream = io.BytesIO(b"# Heading\n\nmarkdown detection text")
    result = StreamDetector.ensure_stream_info(stream, InputInfo())
    assert result.extension == ".md"
    assert result.is_text is True
    assert result.encoding  # normalized for text inputs
    assert stream.tell() == 0


def test_ensure_on_non_seekable_without_info_raises():
    # Magika requires a BinaryIO; a bare RawIOBase cannot be probed.
    # (Toa.convert buffers non-seekable streams before detection, and
    # callers can always pass expected InputInfo to skip probing -
    # see test_ensure_returns_expected_info_without_touching_stream.)
    stream = _NonSeekable(b'{"a": 1}')
    with pytest.raises(StreamDetectionError):
        StreamDetector.ensure_stream_info(stream, None)
