import io
from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO

import charset_normalizer
from magika import Magika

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
                print(f"Error detecting stream: {e}")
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
            # Record current stream cursor
            original_pos = stream.tell()
            # Read sample data
            sample = stream.read(sample_size)
            # restore cursor
            stream.seek(original_pos)

            # detect the encoding
            result = charset_normalizer.detect(sample)
            encoding = result.get("encoding")
            return encoding

        except Exception as e:
            print(f"Error detecting encoding: {e}")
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
            raise Exception(f"Error detecting MIME type, error: {str(e)}") from e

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

        try:
            # Record current stream cursor
            original_pos = stream.tell()

            # Infer extension and MIME type based on the stream.
            if excepted_stream_info and not excepted_stream_info.is_empty:
                return excepted_stream_info
            else:
                input_info = StreamDetector.get_stream_info(stream)

            encoding = None
            if input_info.is_text:
                encoding = input_info.encoding or "utf-8"

            # Obtain the most suitable stream information
            extension = input_info.extension
            mime_type = input_info.mime_type

            input_info = InputInfo(
                extension=extension,
                mime_type=mime_type,
                encoding=encoding,
                is_text=input_info.is_text,
            )

            # restore cursor
            stream.seek(original_pos)
            return input_info
        except Exception as e:
            raise Exception(f"Failed to ensure stream info: {e}") from e
