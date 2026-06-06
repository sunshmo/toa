import json
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..engines import code_preview
from ..utils import InputInfo, OutputInfo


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
        try:
            original_pos = input_stream.tell()
            html_parts: list[str] = ["<table>"]

            if input_info.extension == ".json":
                data = json.load(input_stream)

                headers = list(data.keys())
                html_parts.append("<thead>\n<tr>\n")
                for key in headers:
                    html_parts.append(f"  <th>{key}</th>\n")
                html_parts.append("</tr>\n</thead>\n<tbody>\n")

                html_parts.append("<tr>\n")
                for key in headers:
                    value = data.get(key, "")
                    if isinstance(value, (list, dict)):
                        value = json.dumps(value, ensure_ascii=False)
                    html_parts.append(f"  <td>{value}</td>\n")
                html_parts.append("</tr>\n")

                html_parts.append("</tbody>")
            elif input_info.extension in [".jsonl", ".jsonld"]:
                html_parts = []
                headers = []
                first = True

                for line in input_stream:
                    line = line.strip()
                    if not line:
                        continue

                    parser = json.loads(line)

                    if first:
                        headers = list(parser.keys())

                        html_parts.append("<thead>\n<tr>\n")
                        for key in headers:
                            html_parts.append(f"    <th>{key}</th>\n")
                        html_parts.append("  </tr>\n</thead>\n<tbody>\n")

                        first = False

                    # Generate data rows
                    html_parts.append("  <tr>\n")
                    for key in headers:
                        value = parser.get(key, "")

                        # Avoid displaying [object Object] on the front end.
                        if isinstance(value, (list, dict)):
                            value = json.dumps(value, ensure_ascii=False)

                        html_parts.append(f"    <td>{value}</td>\n")
                    html_parts.append("  </tr>\n")

                html_parts.append("</tbody>")
            html_parts.append("</table>")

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

            return ConversionResult(
                content="\n".join(html_parts),
            )

        except Exception as e:
            raise e
