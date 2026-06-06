import io
from pathlib import Path
from typing import BinaryIO

from ._base_converter import BaseConverter, ConversionResult, ConverterInfo
from ._error import (
    ConversionFailedError,
    ConverterNotFoundError,
    UnsupportedError,
)
from .converters import (
    AudioConverter,
    CsvConverter,
    DocxConverter,
    EmlConverter,
    EpubConverter,
    JsonConverter,
    MsgConverter,
    PdfConverter,
    PptxConverter,
    RSSConverter,
    TextConverter,
    VideoConverter,
    XlsConverter,
    XlsxConverter,
    XmlConverter,
)
from .engines import (
    FTPStreamWrapper,
    WebSocketStreamWrapper,
    get_http_stream,
    get_response_stream_info,
)
from .templates import default_html_wrapper, get_template_info
from .utils import (
    InputInfo,
    OutputInfo,
    StreamDetector,
    URIHelper,
    parse_data_uri,
)


class Toa:
    """Convert documents (txt, markdown, pdf, etc.) to HTML"""

    def __init__(self) -> None:
        self._converters: list[BaseConverter] = []

        self.enable_builtins()

    def enable_builtins(self):
        self.add_converter(TextConverter())
        self.add_converter(CsvConverter())
        self.add_converter(EmlConverter())
        self.add_converter(MsgConverter())
        self.add_converter(JsonConverter())
        self.add_converter(PdfConverter())
        self.add_converter(DocxConverter())
        self.add_converter(XlsxConverter())
        self.add_converter(XlsConverter())
        self.add_converter(PptxConverter())
        self.add_converter(XmlConverter())
        self.add_converter(RSSConverter())
        self.add_converter(EpubConverter())
        self.add_converter(AudioConverter())
        self.add_converter(VideoConverter())

    def disable_converters(self, namelist: list[str]):
        """Disable converter by name"""
        for converter in self._converters:
            if type(converter).__name__ in namelist:
                self._converters.remove(converter)

    def add_converter(self, converter: BaseConverter):
        if converter not in self._converters:
            self._converters.insert(0, converter)

    def remove_converter(self, converter: BaseConverter):
        if converter in self._converters:
            self._converters.remove(converter)

    def list_converters(self) -> list[ConverterInfo]:
        return [
            ConverterInfo(name=type(p).__name__, description=p.__class__.__doc__)
            for p in self._converters
        ]

    def get_converters(self, input_info: InputInfo) -> list[BaseConverter]:
        result: list[BaseConverter] = []

        if input_info.mime_type is None and input_info.extension is None:
            return result

        # Ensure the converter is unique
        for converter in self._converters:
            if len(result) == 0:
                # extension may be empty
                if input_info.extension and input_info.extension in converter.suffixes:
                    result.append(converter)

                # mime_type
                if (
                    input_info.mime_type
                    and input_info.mime_type in converter.mime_types
                ):
                    if converter not in result:
                        result.append(converter)
            else:
                if converter not in result:
                    if (
                        input_info.extension is None
                        and input_info.mime_type is not None
                        and input_info.extension in converter.suffixes
                    ) or (
                        input_info.extension is not None
                        and input_info.mime_type is None
                        and input_info.mime_type in converter.mime_types
                    ):
                        result.append(converter)
        return result

    def convert(
        self,
        input_path: str | Path | BinaryIO,
        input_info: InputInfo | None = None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """
        Args:
            input_path: local files, binary I/O, network streams, or plain strings, etc.
            input_info: Optional stream object information
            output_info: Optional output information
        """
        if isinstance(input_path, str):
            if URIHelper.is_http(input_path):
                return self.convert_http_stream(
                    input_path, input_info, output_info, **kwargs
                )

            if URIHelper.is_ws(input_path):
                return self.convert_ws_stream(
                    input_path, input_info, output_info, **kwargs
                )

            if URIHelper.is_ftp(input_path):
                return self.convert_ftp_stream(
                    input_path, input_info, output_info, **kwargs
                )

            if URIHelper.is_local(input_path):
                return self.convert_local(input_path, input_info, output_info, **kwargs)

            if URIHelper.is_data_uri(input_path):
                return self.convert_data_uri(
                    input_path, input_info, output_info, **kwargs
                )

            # as a string
            return self.convert_string(input_path, input_info, output_info, **kwargs)

        if isinstance(input_path, Path):
            return self.convert_local(input_path, input_info, output_info, **kwargs)

        if StreamDetector.is_binary_stream(input_path):
            return self.convert_stream(
                input_path,
                input_info=StreamDetector.ensure_stream_info(
                    input_path, excepted_stream_info=input_info
                ),
                **kwargs,
            )

        raise UnsupportedError(f"Unsupported file type: {input_path}")

    def convert_http_stream(
        self,
        uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> "ConversionResult":
        """Convert URI to stream"""

        try:
            response = get_http_stream(uri, **kwargs)
            input_info = get_response_stream_info(response, input_info)

            # convert to BytesIO
            stream = io.BytesIO()

            if hasattr(response, "iter_bytes"):
                # ??: If it's a text type, you can try sorting by line.
                for chunk in response.iter_bytes(chunk_size=512):
                    stream.write(chunk)

            stream.seek(0)

            # ensure close
            response.close()

            return self.convert_stream(stream, input_info, output_info, **kwargs)

        except Exception as e:
            raise Exception(f"Failed to fetch stream: {str(e)}") from e
        finally:
            pass

    def convert_ws_stream(
        self,
        uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Convert ws URI to stream"""
        import json

        try:
            # WebSocket does not support seek; data caching is required.
            buffer = io.BytesIO()
            with WebSocketStreamWrapper(
                uri,
                **{
                    "init_message": json.dumps({"toa": "toa"}),
                    **kwargs,
                },
            ) as ftp:
                buffer.write(ftp.read(4096))

            return self.convert_stream(
                buffer,
                input_info=StreamDetector.ensure_stream_info(
                    buffer, excepted_stream_info=input_info
                ),
                output_info=output_info,
                **kwargs,
            )
        except Exception as e:
            raise e
        finally:
            pass

    def convert_ftp_stream(
        self,
        uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Convert ftp URI to stream"""
        try:
            buffer = io.BytesIO()
            with FTPStreamWrapper(uri, **kwargs) as ftp:
                buffer.write(ftp.read(4096))

            return self.convert_stream(
                buffer,
                input_info=StreamDetector.ensure_stream_info(
                    buffer, excepted_stream_info=input_info
                ),
                output_info=output_info,
                **kwargs,
            )
        except Exception as e:
            raise e
        finally:
            pass

    def convert_local(
        self,
        input_path: str | Path,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Converting local files allows for the explicit determination of file information."""
        input_file = Path(input_path)

        try:
            with open(input_file, "rb") as infile:
                return self.convert_stream(
                    infile,
                    StreamDetector.ensure_stream_info(
                        infile,
                        # Predetermined flow information
                        # user expected
                        excepted_stream_info=input_info
                        or InputInfo(extension=input_file.suffix),
                    ),
                    output_info=output_info,
                    **kwargs,
                )
        except Exception as e:
            print(f"Convert local error: {e}")
            raise e

    def convert_data_uri(
        self,
        data_uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Converting a string starting with "data:" and resembling base64 allows you to definitively determine its extension."""
        try:
            data, mime_type, extension, encoding = parse_data_uri(data_uri)

            if input_info and not input_info.is_empty:
                input_info = input_info
            else:
                # Predetermined flow information
                input_info = InputInfo(
                    extension=extension,
                    mime_type=mime_type,
                    encoding=encoding,
                    # It can be determined to be a string.
                    is_text=True if encoding else False,
                )

            stream = io.BytesIO(data)
            original_pos = stream.tell()

            input_info = StreamDetector.ensure_stream_info(stream, input_info)

            stream.seek(original_pos)
            return self.convert_stream(stream, input_info, output_info, **kwargs)
        except Exception as e:
            print(f"Convert local error: {e}")
            raise e

    def convert_string(
        self,
        content: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Treat the input content as a string"""
        encoding = "utf-8"
        try:
            if input_info and not input_info.is_empty:
                input_info = input_info
            else:
                input_info = InputInfo(extension=".txt", encoding=encoding)

            stream = io.BytesIO(content.encode(encoding))

            return self.convert_stream(stream, input_info, output_info, **kwargs)
        except Exception as e:
            print(f"Convert local error: {e}")
            raise e

    def convert_stdin_stream(
        self,
        stream: BinaryIO,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Convert standard input stream"""
        if not stream.seekable():
            buffer = io.BytesIO()
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                buffer.write(chunk)
            buffer.seek(0)
            stream = buffer
            input_info = StreamDetector.ensure_stream_info(stream, input_info)

        if input_info is None:
            raise TypeError("Input stdin stream info cannot be None")

        return self.convert_stream(stream, input_info, output_info, **kwargs)

    def convert_stream(
        self,
        stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """
        Inference based on streams is difficult and prone to errors.

        For example, the same content can exist in files with different file extensions,
        and the actual processing methods will differ.

        Args:
            stream (BinaryIO): file stream
            input_info (InputInfo): Deterministic streaming information
            output_info (OutputInfo): file content output information
        """
        try:
            # Finally, check if the detection stream information exists.
            if input_info is None or (input_info and input_info.is_empty):
                raise Exception("final stream info is empty")

            # Find the corresponding converter based on the inferred information.
            converters = self.get_converters(input_info)

            if not converters:
                raise ConverterNotFoundError("No converters found")

            if len(converters) > 1:
                print("Multiple converters found", converters)

            # Record the exception from the last failure for fallback purposes.
            last_exception = None

            # Record current stream cursor
            original_pos = stream.tell()

            for converter in converters:
                try:
                    if not converter.check_dependencies:
                        raise ModuleNotFoundError(f"Module not found: {converter}")

                    if stream.seekable():
                        stream.seek(0)

                    result = converter.convert(
                        stream, input_info, output_info, **kwargs
                    )

                    result.content = self.render(
                        content=result.content,
                        converter=converter,
                        output_info=output_info,
                        **kwargs,
                    )

                    return result

                except Exception as e:
                    print(f"Converter {converter.__class__.__name__} failed: {str(e)}")
                    last_exception = e
                    continue
                finally:
                    # restore cursor
                    stream.seek(original_pos)

            raise ConversionFailedError(
                "All available converters failed to process the stream."
            ) from last_exception

        except Exception as e:
            print(f"Convert stream error: {e}")
            raise e

    @classmethod
    def render(
        cls,
        content: str,
        converter: BaseConverter,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> str:
        if output_info is None:
            return content
        wrapper_name = output_info.wrapper

        if wrapper_name == "default":
            return default_html_wrapper(content, output_info, **kwargs)

        template_info = get_template_info(content, output_info, **kwargs)
        if wrapper_name is None:
            if template_info.is_empty:
                return content
            return '\n'.join(template_info.links) + content + '\n'.join(template_info.scripts) + '\n'.join(template_info.runs)

        # custom render
        if hasattr(converter, wrapper_name):
            method = getattr(converter, wrapper_name)
            if not callable(method):
                raise TypeError(f"{wrapper_name} is not callable")
            result = method(content, template_info, **kwargs)
            if not isinstance(result, str):
                raise TypeError(
                    f"Expected str from {wrapper_name}, got {type(result).__name__}"
                )
            return result

        raise AttributeError(
            f"Converter {type(converter).__name__} has no method '{wrapper_name}'"
        )

    # static method
    @staticmethod
    def html2md(html_content: str, **options):
        from markdownify import markdownify as md

        try:
            markdown_result = md(
                html_content,
                heading_style="ATX",
                bullets="-",
                strip=["script", "style"],
                autolinks=True,
                **options,
            )

            return markdown_result

        except Exception as e:
            print(f"html2md error: {e}")
            return ""
