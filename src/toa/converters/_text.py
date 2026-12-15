from typing import BinaryIO

from charset_normalizer import from_bytes

from .._base_converter import BaseConverter, ConversionResult
from ..engines import render_markdown
from ..utils import InputInfo, OutputInfo

_HTML_SUFFIXES = {".html", ".htm", ".xhtml", ".xht"}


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
        raw = input_stream.read()
        if input_info.encoding:
            content = raw.decode(input_info.encoding, errors="replace")
        else:
            content = str(from_bytes(raw).best())

        suffix = (input_info.extension or "").lower()
        mime = (input_info.mime_type or "").split(";")[0].strip().lower()

        # HTML input is already HTML: pass it through unchanged rather
        # than running it through the Markdown renderer.
        if suffix in _HTML_SUFFIXES or mime == "text/html":
            return ConversionResult(content=content)

        # Embedded raw HTML is escaped by default for text formats
        # (txt and md alike); pass escape_html=False only for trusted
        # Markdown that intentionally embeds HTML.
        escape_html = bool(kwargs.get("escape_html", True))

        return ConversionResult(
            content=render_markdown(content, escape=escape_html)
        )
