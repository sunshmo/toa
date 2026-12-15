import html
import json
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
    """Normalize parsed JSON of any shape into table rows."""
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return [item if isinstance(item, dict) else {"value": item} for item in data]
    return [{"value": data}]


def _parse_jsonl(raw: bytes) -> list[dict]:
    rows: list[dict] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        rows.append(item if isinstance(item, dict) else {"value": item})
    return rows


def _render_table(rows: list[dict]) -> str:
    if not rows:
        return "<table></table>"

    # Union of keys across all rows, preserving first-seen order.
    headers: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                headers.append(key)

    html_parts = ["<table>", "<thead>\n<tr>\n"]
    for key in headers:
        html_parts.append(f"  <th>{html.escape(str(key))}</th>\n")
    html_parts.append("</tr>\n</thead>\n<tbody>\n")

    for row in rows:
        html_parts.append("<tr>\n")
        for key in headers:
            value = _format_value(row.get(key, ""))
            html_parts.append(f"  <td>{html.escape(value)}</td>\n")
        html_parts.append("  </tr>\n")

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
        original_pos = input_stream.tell()
        raw = input_stream.read()

        extension = (input_info.extension or "").lower()
        if extension in (".jsonl", ".jsonld"):
            rows = _parse_jsonl(raw)
        else:
            try:
                rows = _to_rows(json.loads(raw))
            except (ValueError, UnicodeDecodeError):
                # Not a single JSON document; fall back to line-delimited.
                rows = _parse_jsonl(raw)

        html_parts = [_render_table(rows)]

        # code view
        input_stream.seek(original_pos)
        html_parts.append(
            code_preview(
                input_stream=input_stream,
                input_info=input_info,
                output_info=output_info,
                **kwargs,
            )
        )

        return ConversionResult(content="\n".join(html_parts))
