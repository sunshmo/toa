import io
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..engines import XMLToHTMLHandler, code_preview
from ..utils import InputInfo, OutputInfo


class XmlConverter(BaseConverter):
    """Converter xml content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        """No dependence on third-party libraries"""
        return True

    @property
    def mime_types(self) -> list[str]:
        return [
            "text/xml",
            "application/xml",
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".xml"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:

        try:
            html_parts: list[str] = []

            xml_source = io.BytesIO()
            while True:
                chunk = input_stream.read(8192)
                if not chunk:
                    break
                xml_source.write(chunk)

            input_stream.seek(0)
            xml_source.seek(0)

            # tree view
            html_content = XMLToHTMLHandler.parse(xml_source, **kwargs)
            html_parts.append(html_content)

            html_parts.append(
                code_preview(
                    input_stream=input_stream,
                    input_info=input_info,
                    output_info=output_info,
                )
            )

            return ConversionResult(content="\n".join(html_parts))

        except Exception as e:
            raise e
