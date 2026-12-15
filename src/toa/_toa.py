import asyncio
import io
import logging
from pathlib import Path
from typing import BinaryIO

from ._base_converter import BaseConverter, ConversionResult, ConverterInfo
from ._error import (
    ConversionFailedError,
    ConverterNotFoundError,
    FetchError,
    InputTooLargeError,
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
    aget_http_stream,
    aget_ws_bytes,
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

logger = logging.getLogger(__name__)


class Toa:
    """Convert documents (txt, markdown, pdf, etc.) to HTML"""

    def __init__(self, max_bytes: int | None = None) -> None:
        """
        Args:
            max_bytes: Optional input size limit in bytes. Inputs larger
                than this raise :class:`InputTooLargeError` instead of
                being loaded into memory. ``None`` (default) is unlimited.
        """
        if max_bytes is not None and max_bytes < 0:
            raise ValueError("max_bytes must be >= 0 or None")
        self.max_bytes = max_bytes
        self._converters: list[BaseConverter] = []

        self.enable_builtins()

    def _check_size(self, size: int) -> None:
        if self.max_bytes is not None and size > self.max_bytes:
            raise InputTooLargeError(
                f"Input size {size} bytes exceeds limit of {self.max_bytes} bytes"
            )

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
        # Rebuild rather than remove() while iterating, which skips the
        # element following each removed one.
        self._converters = [
            converter
            for converter in self._converters
            if type(converter).__name__ not in namelist
        ]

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
        """Converters matching extension first, then MIME type, deduplicated.

        Extension matches take priority; MIME-only matches are appended as
        fallbacks so ``convert_stream`` can retry with another converter
        when the first one fails on a mislabeled stream.
        """
        if input_info.mime_type is None and input_info.extension is None:
            return []

        extension = input_info.extension.lower() if input_info.extension else None
        if extension and not extension.startswith("."):
            extension = f".{extension}"
        mime_type = (
            input_info.mime_type.split(";")[0].strip().lower()
            if input_info.mime_type
            else None
        )

        def matches_suffix(converter: BaseConverter) -> bool:
            return extension is not None and extension in [
                suffix.lower() for suffix in converter.suffixes
            ]

        def matches_mime(converter: BaseConverter) -> bool:
            return mime_type is not None and mime_type in [
                declared.lower() for declared in converter.mime_types
            ]

        by_extension = [c for c in self._converters if matches_suffix(c)]
        by_mime = [
            c for c in self._converters if c not in by_extension and matches_mime(c)
        ]
        return by_extension + by_mime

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
            # Buffer non-seekable streams first: type detection reads the
            # stream, which would otherwise consume the caller's data.
            try:
                seekable = input_path.seekable()
            except Exception:
                seekable = False
            if not seekable:
                input_path = self._drain_stream(input_path, max_bytes=self.max_bytes)
            return self.convert_stream(
                input_path,
                input_info=StreamDetector.ensure_stream_info(
                    input_path, excepted_stream_info=input_info
                ),
                output_info=output_info,
                **kwargs,
            )

        raise UnsupportedError(f"Unsupported file type: {input_path}")

    async def aconvert(
        self,
        input_path: str | Path | BinaryIO,
        input_info: InputInfo | None = None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Async variant of :meth:`convert`.

        HTTP and WebSocket payloads are fetched natively async. Local
        files, plain strings, data URIs, FTP (no async stdlib client)
        and the CPU-bound converters run in a worker thread, so the
        event loop is never blocked by conversion work.
        """
        if isinstance(input_path, str):
            if URIHelper.is_http(input_path):
                return await self.aconvert_http_stream(
                    input_path, input_info, output_info, **kwargs
                )

            if URIHelper.is_ws(input_path):
                return await self.aconvert_ws_stream(
                    input_path, input_info, output_info, **kwargs
                )

            if URIHelper.is_ftp(input_path):
                return await asyncio.to_thread(
                    self.convert_ftp_stream,
                    input_path,
                    input_info,
                    output_info,
                    **kwargs,
                )

        return await asyncio.to_thread(
            self.convert, input_path, input_info, output_info, **kwargs
        )

    async def aconvert_http_stream(
        self,
        uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Fetch an HTTP(S) URI asynchronously and convert its payload."""
        transport_kwargs, converter_kwargs = self._split_transport_kwargs(
            dict(kwargs), ("timeout", "headers", "follow_redirects")
        )
        response = None
        try:
            response = await aget_http_stream(uri, **transport_kwargs)
            self._check_size(len(response.content))
            resolved_info = get_response_stream_info(response, input_info)
            stream = io.BytesIO(response.content)

            def _convert() -> ConversionResult:
                info = resolved_info
                if info.is_empty:
                    info = StreamDetector.ensure_stream_info(stream, None)
                    stream.seek(0)
                return self.convert_stream(
                    stream, info, output_info, **converter_kwargs
                )

            return await asyncio.to_thread(_convert)
        except (FetchError, InputTooLargeError):
            raise
        except Exception as e:
            raise ConversionFailedError(f"Failed to fetch stream: {e}") from e
        finally:
            if response is not None:
                await response.aclose()

    async def aconvert_ws_stream(
        self,
        uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Receive a WebSocket payload asynchronously and convert it."""
        import json

        transport_kwargs, converter_kwargs = self._split_transport_kwargs(
            dict(kwargs), ("timeout", "subprotocols", "init_message")
        )
        data = await aget_ws_bytes(
            uri,
            **{
                "init_message": json.dumps({"toa": "toa"}),
                **transport_kwargs,
            },
        )
        return await self._aconvert_bytes(
            data, input_info, output_info, **converter_kwargs
        )

    async def _aconvert_bytes(
        self,
        data: bytes,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        self._check_size(len(data))
        stream = io.BytesIO(data)

        def _convert() -> ConversionResult:
            info = StreamDetector.ensure_stream_info(stream, input_info)
            stream.seek(0)
            return self.convert_stream(stream, info, output_info, **kwargs)

        return await asyncio.to_thread(_convert)

    async def aconvert_stdin_stream(
        self,
        stream: BinaryIO,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Async variant of :meth:`convert_stdin_stream` (runs in a thread)."""
        return await asyncio.to_thread(
            self.convert_stdin_stream, stream, input_info, output_info, **kwargs
        )

    @staticmethod
    def _drain_stream(
        stream: BinaryIO, chunk_size: int = 8192, max_bytes: int | None = None
    ) -> io.BytesIO:
        """Read a (possibly non-seekable) stream to EOF into a seekable buffer.

        Aborts with :class:`InputTooLargeError` as soon as ``max_bytes``
        is exceeded, so an oversized stream is not fully buffered.
        """
        buffer = io.BytesIO()
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            buffer.write(chunk)
            if max_bytes is not None and buffer.tell() > max_bytes:
                raise InputTooLargeError(
                    f"Input exceeds limit of {max_bytes} bytes"
                )
        buffer.seek(0)
        return buffer

    @staticmethod
    def _split_transport_kwargs(
        kwargs: dict, transport_keys: tuple[str, ...]
    ) -> tuple[dict, dict]:
        """Split kwargs into (transport-specific, converter-facing) dicts."""
        transport = {k: kwargs.pop(k) for k in transport_keys if k in kwargs}
        return transport, kwargs

    def convert_http_stream(
        self,
        uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> "ConversionResult":
        """Convert URI to stream"""
        transport_kwargs, converter_kwargs = self._split_transport_kwargs(
            dict(kwargs), ("timeout", "headers", "follow_redirects")
        )
        response = None
        try:
            response = get_http_stream(uri, **transport_kwargs)
            resolved_info = get_response_stream_info(response, input_info)

            stream = io.BytesIO()
            if hasattr(response, "iter_bytes"):
                for chunk in response.iter_bytes(chunk_size=65536):
                    stream.write(chunk)
                    # Abort early instead of buffering an oversized body.
                    self._check_size(stream.tell())

            stream.seek(0)
            if resolved_info.is_empty:
                resolved_info = StreamDetector.ensure_stream_info(stream, None)
                stream.seek(0)
            return self.convert_stream(
                stream, resolved_info, output_info, **converter_kwargs
            )
        except (FetchError, InputTooLargeError):
            raise
        except Exception as e:
            raise ConversionFailedError(f"Failed to fetch stream: {e}") from e
        finally:
            if response is not None:
                response.close()

    def convert_ws_stream(
        self,
        uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Convert ws URI to stream"""
        import json

        transport_kwargs, converter_kwargs = self._split_transport_kwargs(
            dict(kwargs), ("timeout", "subprotocols", "init_message")
        )
        # WebSocket does not support seek; drain the whole stream (a single
        # read(4096) would truncate anything larger) into a seekable buffer.
        with WebSocketStreamWrapper(
            uri,
            **{
                "init_message": json.dumps({"toa": "toa"}),
                **transport_kwargs,
            },
        ) as ws:
            buffer = self._drain_stream(ws, max_bytes=self.max_bytes)

        return self.convert_stream(
            buffer,
            input_info=StreamDetector.ensure_stream_info(
                buffer, excepted_stream_info=input_info
            ),
            output_info=output_info,
            **converter_kwargs,
        )

    def convert_ftp_stream(
        self,
        uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Convert ftp URI to stream"""
        transport_kwargs, converter_kwargs = self._split_transport_kwargs(
            dict(kwargs), ("timeout", "username", "password", "passive")
        )
        with FTPStreamWrapper(uri, **transport_kwargs) as ftp_stream:
            buffer = self._drain_stream(ftp_stream, max_bytes=self.max_bytes)

        return self.convert_stream(
            buffer,
            input_info=StreamDetector.ensure_stream_info(
                buffer, excepted_stream_info=input_info
            ),
            output_info=output_info,
            **converter_kwargs,
        )

    def convert_local(
        self,
        input_path: str | Path,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Converting local files allows for the explicit determination of file information."""
        input_file = Path(input_path)
        if isinstance(input_path, str) and input_path.startswith("file:"):
            from urllib.parse import unquote, urlparse

            input_file = Path(unquote(urlparse(input_path).path))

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

    def convert_data_uri(
        self,
        data_uri: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Converting a string starting with "data:" and resembling base64 allows you to definitively determine its extension."""
        data, mime_type, extension, encoding = parse_data_uri(data_uri)

        if not (input_info and not input_info.is_empty):
            input_info = InputInfo(
                extension=extension,
                mime_type=mime_type,
                encoding=encoding,
                is_text=bool(encoding),
            )

        stream = io.BytesIO(data)
        resolved_info = StreamDetector.ensure_stream_info(stream, input_info)
        stream.seek(0)
        return self.convert_stream(stream, resolved_info, output_info, **kwargs)

    def convert_string(
        self,
        content: str,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Treat the input content as a string"""
        encoding = "utf-8"
        if not (input_info and not input_info.is_empty):
            input_info = InputInfo(extension=".txt", encoding=encoding)

        stream = io.BytesIO(content.encode(encoding))
        return self.convert_stream(stream, input_info, output_info, **kwargs)

    def convert_stdin_stream(
        self,
        stream: BinaryIO,
        input_info: InputInfo | None,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        """Convert standard input stream"""
        try:
            seekable = stream.seekable()
        except Exception:
            seekable = False
        if not seekable:
            stream = self._drain_stream(stream, max_bytes=self.max_bytes)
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
        if input_info is None or input_info.is_empty:
            raise ValueError("final stream info is empty")

        # Non-seekable streams (sockets, pipes) cannot be rewound between
        # converter attempts, so buffer them once up front.
        try:
            seekable = stream.seekable()
        except Exception:
            seekable = False
        if not seekable:
            stream = self._drain_stream(stream, max_bytes=self.max_bytes)
        elif self.max_bytes is not None:
            # Seekable input: measure remaining bytes without reading them.
            try:
                pos = stream.tell()
                stream.seek(0, io.SEEK_END)
                size = stream.tell() - pos
                stream.seek(pos)
                self._check_size(size)
            except InputTooLargeError:
                raise
            except Exception:
                pass  # Size unknown; proceed without the guard.

        # Find the corresponding converter based on the inferred information.
        converters = self.get_converters(input_info)

        if not converters:
            raise ConverterNotFoundError(
                f"No converters found for extension={input_info.extension!r} "
                f"mime_type={input_info.mime_type!r}"
            )

        if len(converters) > 1:
            logger.debug("Multiple converters found: %s", converters)

        try:
            original_pos = stream.tell()
        except Exception:
            original_pos = 0

        last_exception: Exception | None = None
        for converter in converters:
            try:
                if not converter.check_dependencies:
                    raise ModuleNotFoundError(f"Module not found: {converter}")

                stream.seek(original_pos)

                result = converter.convert(stream, input_info, output_info, **kwargs)

                result.content = self.render(
                    content=result.content,
                    converter=converter,
                    output_info=output_info,
                    **kwargs,
                )
                return result

            except Exception as e:
                logger.warning(
                    "Converter %s failed: %s", converter.__class__.__name__, e
                )
                last_exception = e
            finally:
                try:
                    stream.seek(original_pos)
                except Exception:
                    pass

        raise ConversionFailedError(
            "All available converters failed to process the stream."
        ) from last_exception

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
            # template_info.html_content carries transforms (e.g. mermaid);
            # fall back to the raw content when no transform ran.
            body = template_info.html_content or content
            return (
                "\n".join(template_info.links)
                + body
                + "\n".join(template_info.scripts)
                + "\n".join(template_info.runs)
            )

        # Custom render: only public callables defined on the converter
        # class may be selected by name. This prevents wrapper strings
        # such as "__class__" or "convert" from reaching arbitrary
        # attributes.
        if not wrapper_name.startswith("_"):
            method = getattr(converter, wrapper_name, None)
            if callable(method):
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
            return md(
                html_content,
                heading_style="ATX",
                bullets="-",
                strip=["script", "style"],
                autolinks=True,
                **options,
            )
        except Exception:
            logger.exception("html2md failed")
            return ""
