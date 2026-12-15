import html
from typing import BinaryIO
from urllib.parse import urlparse

from .._base_converter import BaseConverter, ConversionResult
from ..utils import InputInfo, OutputInfo

try:
    import feedparser

    _feedparser_available = True
except ImportError:
    _feedparser_available = False


def _safe_href(url: str) -> str:
    """Attribute-escaped href restricted to http/https or relative URLs."""
    url = (url or "").strip()
    scheme = urlparse(url).scheme.lower()
    if scheme and scheme not in ("http", "https"):
        return "#"
    return html.escape(url, quote=True)


class RSSConverter(BaseConverter):
    """Converter rss file content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return _feedparser_available

    @property
    def mime_types(self) -> list[str]:
        return [
            "application/rss+xml",
            "application/atom+xml",
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".rss", ".atom"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        try:
            feed = feedparser.parse(input_stream)

            html_parts = [
                """
                <style>
                    .entry {
                        border-bottom: 1px solid #ddd;padding: 20px 0;margin-bottom: 20px;
                        &-title { font-size: 20px; margin: 0 0 10px 0; }
                        &-title a { color: #333; text-decoration: none; }
                        &-title a:hover { text-decoration: underline; }
                        &-meta { color: #666; font-size: 12px; margin-bottom: 10px; }
                        &-summary { line-height: 1.6; }
                    }
                </style>
                """,
                f"<h1>{html.escape(str(getattr(feed.feed, 'title', '') or ''))}</h1>",
            ]

            description = getattr(feed.feed, "description", None)
            if description:
                html_parts.append(f"<p>{html.escape(str(description))}</p>")

            for entry in feed.entries[:20]:  # latest 20
                html_parts.append('<div class="entry">')
                html_parts.append(
                    f'<h2 class="entry-title"><a href="{_safe_href(str(getattr(entry, "link", "") or ""))}">'
                    f"{html.escape(str(getattr(entry, 'title', '') or ''))}</a></h2>"
                )
                html_parts.append(
                    f'<div class="entry-meta">Posted in: {html.escape(str(entry.get("published", "Unknow")))}</div>'
                )

                summary = getattr(entry, "summary", None)
                if summary:
                    html_parts.append(
                        f'<div class="entry-summary">{html.escape(str(summary))}</div>'
                    )

                html_parts.append("</div>")

            html_content = "\n".join(html_parts)

            return ConversionResult(content=html_content)

        except Exception as e:
            raise e
