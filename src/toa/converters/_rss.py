from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..utils import InputInfo, OutputInfo

try:
    import feedparser

    _feedparser_available = True
except ImportError:
    _feedparser_available = False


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
                f"<h1>{feed.feed.title}</h1>",
            ]

            if hasattr(feed.feed, "description"):
                html_parts.append(f"<p>{feed.feed.description}</p>")

            for entry in feed.entries[:20]:  # latest 20
                html_parts.append('<div class="entry">')
                html_parts.append(
                    f'<h2 class="entry-title"><a href="{entry.link}">{entry.title}</a></h2>'
                )
                html_parts.append(
                    f'<div class="entry-meta">Posted in: {entry.get("published", "Unknow")}</div>'
                )

                if hasattr(entry, "summary"):
                    html_parts.append(
                        f'<div class="entry-summary">{entry.summary}</div>'
                    )

                html_parts.append("</div>")

            html_content = "\n".join(html_parts)

            return ConversionResult(content=html_content)

        except Exception as e:
            raise e
