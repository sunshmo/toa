import html
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..utils import InputInfo, OutputInfo

try:
    import xlrd

    _xlrd_available = True
except ImportError:
    _xlrd_available = False


def _convert_xls(
    input_stream,
    input_info: InputInfo,
    output_info: OutputInfo | None = None,
    **kwargs,
):
    import os
    import tempfile

    tmp_file_path = None
    try:
        with tempfile.NamedTemporaryFile(
            suffix=input_info.extension or ".xls", delete=False
        ) as tmp_file:
            tmp_file_path = tmp_file.name

            while True:
                chunk = input_stream.read(8192)
                if not chunk:
                    break
                tmp_file.write(chunk)
            tmp_file.flush()

        html_parts = []

        # `on_demand=True` will improve performance
        wb = xlrd.open_workbook(tmp_file_path, on_demand=True)

        for sheet_name in wb.sheet_names():
            html_parts.append(f"<h2>{html.escape(str(sheet_name))}</h2>")
            html_parts.append("<table><tbody>")

            sheet = wb.sheet_by_name(sheet_name)

            for row_idx in range(sheet.nrows):
                row = sheet.row_values(row_idx)

                if not any(str(c).strip() for c in row if c is not None):
                    continue

                cleaned_row = []
                for c in row:
                    c_str = str(c) if c is not None else ""
                    if isinstance(c, float) and c.is_integer():
                        c_str = str(int(c))
                    cleaned_row.append(c_str)

                # write tr element
                if row_idx == 0:
                    html_parts.append(
                        "<tr>"
                        + "".join(
                            f"<th>{html.escape(c)}</th>" for c in cleaned_row
                        )
                        + "</tr>"
                    )
                else:
                    html_parts.append(
                        "<tr>"
                        + "".join(
                            f"<td>{html.escape(c)}</td>" for c in cleaned_row
                        )
                        + "</tr>"
                    )

            html_parts.append("</tbody></table>")

            # Once a sheet is processed, it is immediately released from memory.
            wb.unload_sheet(sheet_name)

        wb.release_resources()

        return "\n".join(html_parts)

    finally:
        # remove tmp file
        if tmp_file_path and os.path.exists(tmp_file_path):
            os.remove(tmp_file_path)


class XlsConverter(BaseConverter):
    """Converter xls content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return _xlrd_available

    @property
    def mime_types(self) -> list[str]:
        return [
            "application/vnd.ms-excel",
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".xls"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        try:
            content = _convert_xls(input_stream, input_info, output_info, **kwargs)

            return ConversionResult(
                content=content,
            )
        except Exception as e:
            raise e
