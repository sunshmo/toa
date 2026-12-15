import html
import os
import tempfile
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from .._error import ConversionFailedError
from ..engines import MSGParser
from ..utils import InputInfo, OutputInfo


class MsgConverter(BaseConverter):
    """Convert outlook email content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return MSGParser.is_available()

    @property
    def mime_types(self) -> list[str]:
        return ["application/vnd.ms-outlook"]

    @property
    def suffixes(self) -> list[str]:
        # Msg does not detect the mime type
        return [".msg"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        try:
            html_content = self._convert_msg(
                input_stream, input_info, output_info, **kwargs
            )

            return ConversionResult(
                content=html_content,
            )

        except Exception as e:
            raise e

    @classmethod
    def _convert_msg(
        cls,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> str:
        tmp_file_path = None
        try:
            with tempfile.NamedTemporaryFile(
                suffix=input_info.extension or ".msg", delete=False
            ) as tmp_file:
                tmp_file_path = tmp_file.name
                while True:
                    chunk = input_stream.read(8192)
                    if not chunk:
                        break
                    tmp_file.write(chunk)
                tmp_file.flush()

            with MSGParser(
                str(tmp_file_path), output_info.handle_asset if output_info else None
            ) as parser:
                subject = parser.get_subject()
                sender = parser.get_sender_full()
                date = parser.get_date()

                # Get the main content (HTML preferred).
                body_html = parser.get_body_html()
                if body_html:
                    body = body_html
                else:
                    # Plain-text body must not be interpreted as markup.
                    body = f"<pre>{html.escape(parser.get_body_text() or '')}</pre>"

                # if body and '<' in body:
                #     body = self._converter.convert(
                #         BytesIO(body.encode(encoding='UTF-8', errors='ignore')),
                #         input_info=input_info,
                #         **kwargs
                #     )

                attachments = parser.parse_attachments()

                # build html
                html_parts = [
                    f"<h1>{html.escape(str(subject or ''))}</h1>",
                    "<h2>Email info</h2>",
                    "<ul>",
                    f"<li><b>Sender</b>: {html.escape(str(sender or ''))}</li>",
                    # f"<li><b>Receiver</b>: {to_addr}</li>",
                    f"<li><b>Date</b>: {html.escape(str(date or ''))}</li>",
                ]

                # if attachments and save_attachments:
                if attachments:
                    html_parts.append("<h2>Attachments</h2>")
                    html_parts.append("<ul>")
                    for att in attachments:
                        html_parts.append(
                            f"<li>📎{html.escape(str(att.filename))} ({att.size} bytes)</li>"
                        )
                    html_parts.append("</ul>")

                html_parts.append("<h2>Email content</h2>")
                html_parts.append(body)
                html_parts.append("\n")

                # save to disk
                # if save_attachments and attachments:
                #     attach_dir = output_path.parent / f"{output_path.stem}_attachments"
                #     attach_dir.mkdir(exist_ok=True)
                #     for att in attachments:
                #         parser.save_attachment(att, attach_dir)

                return "".join(html_parts)

        except Exception as e:
            raise ConversionFailedError(f"Convert msg to html error: {e}") from e
        finally:
            if tmp_file_path and os.path.exists(tmp_file_path):
                os.remove(tmp_file_path)
