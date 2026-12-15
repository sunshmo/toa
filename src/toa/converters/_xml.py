import io
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..engines import XMLToHTMLHandler, code_preview
from ..utils import InputInfo, OutputInfo


class _NonClosingReader(io.RawIOBase):
    """Delegates reads to *raw* but ignores close().

    ``xml.sax`` closes the byte stream it is handed, which would
    destroy the caller's (seekable) stream before the code preview.
    """

    def __init__(self, raw: BinaryIO):
        self._raw = raw

    def read(self, size: int = -1) -> bytes:
        return self._raw.read(size)

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0) -> int:
        return self._raw.seek(offset, whence)

    def tell(self) -> int:
        return self._raw.tell()

    def close(self) -> None:
        pass


class XmlConverter(BaseConverter):
    """Converter xml content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        """No dependence on third-party libraries"""
        return True

    @property
    def mime_types(self) -> list[str]:
        return [
            "text/xml",
            "application/xml",
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".xml"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        # SAX can consume a seekable stream directly (no whole-file
        # BytesIO copy); the stream is rewound afterwards for the code
        # preview. Non-seekable streams fall back to buffering a copy.
        original_pos: int | None = None
        seekable = False
        try:
            original_pos = input_stream.tell()
            seekable = input_stream.seekable()
        except Exception:
            original_pos = None
            seekable = False

        if seekable and original_pos is not None:
            html_content = XMLToHTMLHandler.parse(
                _NonClosingReader(input_stream), **kwargs
            )
            input_stream.seek(original_pos)
            preview_stream: BinaryIO = input_stream
        else:
            xml_source = io.BytesIO()
            while True:
                chunk = input_stream.read(8192)
                if not chunk:
                    break
                xml_source.write(chunk)
            xml_source.seek(0)
            html_content = XMLToHTMLHandler.parse(
                _NonClosingReader(xml_source), **kwargs
            )
            xml_source.seek(0)
            preview_stream = xml_source

        html_parts = [
            html_content,
            code_preview(
                input_stream=preview_stream,
                input_info=input_info,
                output_info=output_info,
            ),
        ]

        return ConversionResult(content="\n".join(html_parts))
