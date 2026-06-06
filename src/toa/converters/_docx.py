import base64
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..utils import InputInfo, OutputInfo

try:
    import mammoth

    _mammoth_available = True
except ImportError:
    _mammoth_available = False


class DocxConverter(BaseConverter):
    """Converter docx content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return _mammoth_available

    @property
    def mime_types(self) -> list[str]:
        return [
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".docx", ".docm"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        # custom style map
        style_map = """
            p[style-name='Title'] => h1.title
            p[style-name='Heading1'] => h1
            p[style-name='Heading2'] => h2
            p[style-name='Heading3'] => h3
            p[style-name='Subtitle'] => h2.subtitle
            r[style-name='Strong'] => strong
            r[style-name='Emphasis'] => em
            """

        try:

            def convert_image(image):
                """Convert the image to base64."""
                with image.open() as image_bytes:
                    base64_str = base64.b64encode(image_bytes.read()).decode("utf-8")
                    return {"src": f"data:image/png;base64,{base64_str}"}

            result = mammoth.convert_to_html(
                input_stream,
                style_map=style_map,
                convert_image=mammoth.images.img_element(convert_image),
            )
            # warning info
            # print(result.messages)

            return ConversionResult(
                content=result.value,
            )

        except Exception as e:
            raise e
