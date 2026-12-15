import html
import json
from collections.abc import Iterable, Iterator
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..engines import code_preview
from ..utils import InputInfo, OutputInfo


def _format_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _to_rows(data) -> list[dict]:
    """Normalize parsed JSON of any shape into table rows (references only)."""
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return [item if isinstance(item, dict) else {"value": item} for item in data]
    return [{"value": data}]


def _iter_jsonl_rows(stream: BinaryIO) -> Iterator[dict]:
    """Yield JSONL rows one at a time without holding the whole file."""
    for line in stream:
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        yield item if isinstance(item, dict) else {"value": item}


def _parse_jsonl(raw: bytes) -> list[dict]:
    import io

    return list(_iter_jsonl_rows(io.BytesIO(raw)))


def _collect_headers(rows: Iterable[dict]) -> list[str]:
    """Union of keys across rows, preserving first-seen order."""
    headers: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                headers.append(key)
    return headers


def _render_table(rows: Iterable[dict], headers: list[str]) -> str:
    html_parts = ["<table>", "<thead>\n<tr>\n"]
    for key in headers:
        html_parts.append(f"  <th>{html.escape(str(key))}</th>\n")
    html_parts.append("</tr>\n</thead>\n<tbody>\n")

    row_count = 0
    for row in rows:
        row_count += 1
        html_parts.append("<tr>\n")
        for key in headers:
            value = _format_value(row.get(key, ""))
            html_parts.append(f"  <td>{html.escape(value)}</td>\n")
        html_parts.append("  </tr>\n")

    if row_count == 0:
        return "<table></table>"

    html_parts.append("</tbody>")
    html_parts.append("</table>")
    return "\n".join(html_parts)


class JsonConverter(BaseConverter):
    """Convert JSON / JSONL to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return True

    @property
    def mime_types(self) -> list[str]:
        return ["application/json"]

    @property
    def suffixes(self) -> list[str]:
        return [".json", ".jsonl", ".jsonld"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        extension = (input_info.extension or "").lower()
        is_seekable = False
        original_pos = 0
        try:
            original_pos = input_stream.tell()
            is_seekable = input_stream.seekable()
        except Exception:
            is_seekable = False

        preview_stream: BinaryIO = input_stream

        if is_seekable:
            # Two passes over the stream for JSONL: collect the header
            # union first, then render rows one at a time. Neither pass
            # holds the whole file (or all rows) in memory.
            if extension in (".jsonl", ".jsonld"):
                headers = _collect_headers(_iter_jsonl_rows(input_stream))
                input_stream.seek(original_pos)
                table_html = _render_table(
                    _iter_jsonl_rows(input_stream), headers
                )
            else:
                try:
                    data = json.load(input_stream)
                except ValueError:
                    # Not a single JSON document; treat as JSONL.
                    input_stream.seek(original_pos)
                    headers = _collect_headers(_iter_jsonl_rows(input_stream))
                    input_stream.seek(original_pos)
                    table_html = _render_table(
                        _iter_jsonl_rows(input_stream), headers
                    )
                else:
                    rows = _to_rows(data)
                    headers = _collect_headers(rows)
                    table_html = _render_table(rows, headers)
            input_stream.seek(original_pos)
        else:
            # Non-seekable fallback: buffer once (previous behavior).
            import io

            raw = input_stream.read()
            preview_stream = io.BytesIO(raw)
            if extension in (".jsonl", ".jsonld"):
                rows = _parse_jsonl(raw)
            else:
                try:
                    rows = _to_rows(json.loads(raw))
                except ValueError:
                    rows = _parse_jsonl(raw)
            headers = _collect_headers(rows)
            table_html = _render_table(rows, headers)

        html_parts = [
            table_html,
            code_preview(
                input_stream=preview_stream,
                input_info=input_info,
                output_info=output_info,
                **kwargs,
            ),
        ]

        return ConversionResult(content="\n".join(html_parts))
