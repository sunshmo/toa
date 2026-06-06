from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..engines import EpubToSingleHtmlConverter
from ..utils import InputInfo, OutputInfo


class EpubConverter(BaseConverter):
    """Converter epub file content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return EpubToSingleHtmlConverter.is_available()

    @property
    def mime_types(self) -> list[str]:
        return ["application/epub+zip", "application/epub", "application/x-epub+zip"]

    @property
    def suffixes(self) -> list[str]:
        return [".epub"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        engine = output_info.engine if output_info else "default"

        try:
            if engine == "default":
                converter = EpubToSingleHtmlConverter(
                    input_stream,
                    handle_asset=output_info.handle_asset if output_info else None,
                )
                content = converter.to_html()
            else:
                content = f"""<script src="https://cdn.jsdelivr.net/npm/jszip@3.10.1/dist/jszip.min.js"></script>
                <script src="https://cdn.jsdelivr.net/npm/epubjs@0.3.93/dist/epub.js"></script>
                <div id="epub-viewer"></div>
                <script>
                  var book = ePub({output_info.source_url if output_info else None});
                  var rendition = book.renderTo("epub-viewer", {{ width: 600, height: 800 }});
                  rendition.display();
                </script>"""

            return ConversionResult(content=content)

        except Exception as e:
            raise e
