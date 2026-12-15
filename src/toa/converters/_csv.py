import html
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..utils import InputInfo, OutputInfo

try:
    import pandas as pd

    _pandas_available = True
except ImportError:
    _pandas_available = False


class CsvConverter(BaseConverter):
    """Convert CSV content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return _pandas_available

    @property
    def mime_types(self) -> list[str]:
        return ["text/csv", "application/csv"]

    @property
    def suffixes(self) -> list[str]:
        return [".csv"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        try:
            html_parts = []
            first = True

            for chunk in pd.read_csv(input_stream, chunksize=1024):
                if first:
                    html_parts.append(chunk.to_html(index=False))
                    first = False
                else:
                    html_rows = []
                    for _, row in chunk.iterrows():
                        row_html = (
                            "<tr>"
                            + "".join(
                                f"<td>{html.escape(str(cell))}</td>" for cell in row
                            )
                            + "</tr>"
                        )
                        html_rows.append(row_html)
                    html_parts.append("\n".join(html_rows))

            html_content = f"<table>{''.join(html_parts)}</table>"

            return ConversionResult(content=html_content)

        except Exception as e:
            raise e
