from typing import BinaryIO

from charset_normalizer import from_bytes

from .._base_converter import BaseConverter, ConversionResult
from ..engines import html_converter
from ..utils import InputInfo, OutputInfo


class TextConverter(BaseConverter):
    """Convert a plain text file content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        """Basic capability, don't need to check"""
        return True

    @property
    def mime_types(self) -> list[str]:
        return ["text/plain", "text/html", "text/markdown"]

    @property
    def suffixes(self) -> list[str]:
        return [
            ".txt",
            ".text",
            ".md",
            ".markdown",
            ".html",
            ".htm",
            ".xhtml",
            ".xht",
        ]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        try:
            if input_info.encoding:
                content = input_stream.read().decode(input_info.encoding)
            else:
                content = str(from_bytes(input_stream.read()).best())

            html_content = html_converter(content)

            return ConversionResult(content=html_content)

        except Exception as e:
            raise e
