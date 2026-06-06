import os
import tempfile
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..utils import InputInfo, OutputInfo

try:
    from openpyxl import load_workbook

    _openpyxl_available = True
except ImportError:
    _openpyxl_available = False


def _convert_xlsx(
    input_stream,
    input_info: InputInfo,
    output_info: OutputInfo | None = None,
    **kwargs,
) -> str:
    tmp_file_path = None

    original_pos = input_stream.tell()
    try:
        # write stream to tmp file
        with tempfile.NamedTemporaryFile(
            suffix=input_info.extension or ".xlsx", delete=False
        ) as tmp_file:
            tmp_file_path = tmp_file.name
            while True:
                chunk = input_stream.read(8192)
                if not chunk:
                    break
                tmp_file.write(chunk)
            tmp_file.flush()

        html_parts = []

        wb = load_workbook(filename=tmp_file_path, read_only=True, data_only=True)

        # read sheet
        for sheet_name in wb.sheetnames:
            html_parts.append(f"<h2>{sheet_name}</h2>")
            html_parts.append("<table>")

            sheet = wb[sheet_name]

            # read -> convert
            for is_first_row, row in enumerate(sheet.iter_rows(values_only=True)):
                # empty
                if not any(row):
                    continue

                if is_first_row == 0:
                    html_parts.append(
                        "<tr>"
                        + "".join(
                            f"<th>{str(c) if c is not None else ''}</th>" for c in row
                        )
                        + "</tr>"
                    )
                else:
                    html_parts.append(
                        "<tr>"
                        + "".join(
                            f"<td>{str(c) if c is not None else ''}</td>" for c in row
                        )
                        + "</tr>"
                    )

            html_parts.append("</table>")

        wb.close()
        return "\n".join(html_parts)

    finally:
        input_stream.seek(original_pos)
        # clear
        if tmp_file_path and os.path.exists(tmp_file_path):
            os.remove(tmp_file_path)


class XlsxConverter(BaseConverter):
    """Converter xlsx content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return _openpyxl_available

    @property
    def mime_types(self) -> list[str]:
        return [
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".xlsx", ".xlsm"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        try:
            content = _convert_xlsx(input_stream, input_info, output_info, **kwargs)

            return ConversionResult(
                content=content,
            )
        except Exception as e:
            raise e
