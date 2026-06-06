from typing import BinaryIO

from ..utils import InputInfo, OutputInfo


def code_preview(
    input_stream: BinaryIO,
    input_info: InputInfo,
    output_info: OutputInfo | None = None,
    **kwargs,
) -> str:
    from charset_normalizer import from_bytes
    from pygments import highlight
    from pygments.formatters import HtmlFormatter
    from pygments.lexers import XmlLexer

    # code view
    if input_info.encoding:
        xml_code = input_stream.read().decode(input_info.encoding)
    else:
        xml_code = str(from_bytes(input_stream.read()).best())

    html_parts: list[str] = []

    lexer = XmlLexer()
    formatter = HtmlFormatter(
        style="colorful", linenos=True, linenostart=1, noclasses=False, wrapcode=True
    )
    # css = formatter.get_style_defs(".highlight")
    # html_parts.append(f"<style>{css}</style>")

    html_content = highlight(xml_code, lexer, formatter)
    html_parts.append(html_content)

    return "\n".join(html_parts)
