import io
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO

import charset_normalizer
from magika import Magika

from .._error import StreamDetectionError

logger = logging.getLogger(__name__)

_magi_instance = Magika()


@dataclass(kw_only=True, frozen=True)
class InputInfo:
    extension: str | None = None
    mime_type: str | None = None

    is_text: bool | None = None
    # `is_text` must be set to True for the condition to take effect.
    encoding: str | None = None

    # audio / video rec
    language: str | None = None

    @property
    def is_empty(self) -> bool:
        """Check if all attributes are None (or False for is_text)"""
        return all(
            [
                self.extension is None,
                self.mime_type is None,
                self.is_text is None,
                self.encoding is None,
                self.language is None,
            ]
        )


@dataclass(kw_only=True, frozen=True)
class OutputInfo:
    """
    output information
    """

    # Only CLI tools output file. The results are output to the terminal.
    filename: str | None = None

    # engine should be used to render the HTML content
    engine: str | None = None

    # The name of the wrapper used to wrap HTML fragments.
    wrapper: str | None = None
    mermaid: bool | None = None  # Enable Mermaid diagram rendering
    highlight: bool | None = None  # Enable highlight
    formula: bool | None = None  # Enable mathematical formula rendering

    # source file address. for pdf, audio file, video file, etc.
    source_url: str | None = None
    # Process static resource files other than HTML and return the processed resource address.
    #
    # The original file might be a single file, but it could actually be a compressed archive containing
    # multiple files. After processing it into an HTML file, accurate file path information is required.
    handle_asset: Callable[[bytes, str], str] | None = None

    # video
    frame_interval: float | None = None

    @property
    def is_empty(self) -> bool:
        return all(
            [
                self.filename is None,
                self.engine is None,
                self.wrapper is None,
            ]
        )


@dataclass(frozen=True)
class StreamDetector:
    """Stream type and encoding detector"""

    @staticmethod
    def is_stream(obj: object) -> bool:
        """Check if it is a stream object"""
        return hasattr(obj, "read") and callable(obj.read)

    @staticmethod
    def is_binary_stream(stream: object) -> bool:
        """Determine if it is a binary stream"""
        if not hasattr(stream, "read"):
            return False

        # Check if it is a text stream
        if StreamDetector.is_text_stream(stream):
            return False

        # Standard binary stream type
        if isinstance(stream, (io.BytesIO, io.BufferedIOBase, io.RawIOBase)):
            return True

        # Special check: Some stream objects may not inherit from these base classes.
        # Such as：socket, http.client.HTTPResponse
        if hasattr(stream, "read") and hasattr(stream, "close"):
            # Try reading a byte to determine its type
            try:
                pos = stream.tell() if hasattr(stream, "tell") else None
                sample = stream.read(1)
                if pos is not None and hasattr(stream, "seek"):
                    stream.seek(pos)
                return isinstance(sample, bytes)
            except Exception as e:
                logger.debug("Error detecting stream type: %s", e)
                pass

        return False

    @staticmethod
    def is_text_stream(stream: object) -> bool:
        """
        Determine if it is a text stream

        To determine if it is a text stream, it is best to choose an appropriate encoding for text streams to prevent garbled characters.
        """
        return isinstance(stream, io.TextIOBase)

    @staticmethod
    def detect_text_encoding(stream: BinaryIO, sample_size: int = 8192) -> str | None:
        """
        Detect the encoding of the stream - prevent garbled characters (**text stream**).

        Args:
            stream: BinaryIO
            sample_size: Used to detect sample size (in bytes)

        Returns:
            The detected encoding name will be returned as None if the attempt fails.
        """
        try:
            # Sampling requires rewinding; never consume a non-seekable stream.
            try:
                original_pos = stream.tell()
            except Exception:
                return None
            # Read sample data
            sample = stream.read(sample_size)
            # restore cursor
            stream.seek(original_pos)

            # detect the encoding
            result = charset_normalizer.detect(sample)
            encoding = result.get("encoding")
            return encoding

        except Exception as e:
            logger.debug("Error detecting encoding: %s", e)
            return None

    @staticmethod
    def get_stream_info(stream: BinaryIO) -> InputInfo:
        """
        get information from binary stream

        Args:
            stream: file stream

        Returns:
            - extension: does not necessarily exist
            - mime_type The same type of file may produce multiple results. For example, xlsx can be recognized as `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`、`application/octet-stream`、`application/zip`
        """
        try:
            mime = _magi_instance.identify_stream(stream)
            extensions = [f".{ext}" for ext in mime.output.extensions]
            encoding = None

            if mime.output.is_text:
                encoding = StreamDetector.detect_text_encoding(stream)

            return InputInfo(
                is_text=mime.output.is_text,
                encoding=encoding,
                extension=extensions[0] if len(extensions) else None,
                mime_type=mime.output.mime_type,
            )
        except Exception as e:
            raise StreamDetectionError(
                f"Error detecting MIME type, error: {e}"
            ) from e

    @staticmethod
    def ensure_stream_info(
        stream: BinaryIO, excepted_stream_info: InputInfo | None = None
    ) -> InputInfo:
        """
        ensure the stream info.
        If the stream information is explicitly specified, meaning the value of `excepted_stream_info`
        is not considered empty, the default stream information detection will not be triggered.
        This is useful in custom plugin scenarios or when you want to override the default capabilities.

        Args:
            stream: The stream being detected
            excepted_stream_info: default value is None. If you have already implemented a custom plugin and want it to work properly, you can explicitly specify the stream information.
        """

        # Expected info short-circuits without touching the stream at all.
        # This matters for non-seekable streams, where tell()/seek() raise.
        if excepted_stream_info and not excepted_stream_info.is_empty:
            return excepted_stream_info

        try:
            try:
                original_pos = stream.tell()
            except Exception:
                original_pos = None

            detected = StreamDetector.get_stream_info(stream)

            encoding = None
            if detected.is_text:
                encoding = detected.encoding or "utf-8"

            input_info = InputInfo(
                extension=detected.extension,
                mime_type=detected.mime_type,
                encoding=encoding,
                is_text=detected.is_text,
            )

            # restore cursor when the stream supports it
            if original_pos is not None:
                try:
                    stream.seek(original_pos)
                except Exception:
                    pass
            return input_info
        except Exception as e:
            raise StreamDetectionError(f"Failed to ensure stream info: {e}") from e
