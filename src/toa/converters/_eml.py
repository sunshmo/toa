import html
from collections.abc import Callable
from email import policy
from email.parser import BytesParser
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from .._error import ConversionFailedError
from ..utils import InputInfo, OutputInfo


def eml_to_html(msg, handle_asset: Callable[[bytes, str], str] | None) -> str:
    """Convert EML files to HTML"""
    html_parts = [
        '<div class="email-header">',
        "<h2>Email details</h2>",
        f"<p><strong>sender:</strong> {html.escape(msg.get('From', ''))}</p>",
        f"<p><strong>recipient:</strong> {html.escape(msg.get('To', ''))}</p>",
        f"<p><strong>CC:</strong> {html.escape(msg.get('Cc', ''))}</p>",
        f"<p><strong>subject:</strong> {html.escape(msg.get('Subject', ''))}</p>",
        f"<p><strong>date:</strong> {html.escape(msg.get('Date', ''))}</p>",
        "</div>",
        '<div class="email-body">',
    ]

    body_html = extract_email_body(msg)
    html_parts.append(body_html)

    # attachment
    attachments = extract_attachments(msg, handle_asset)
    if attachments:
        html_parts.append('<div class="attachments">')
        html_parts.append("<h3>attachments</h3><ul>")
        for att in attachments:
            safe_att = html.escape(str(att), quote=True)
            html_parts.append(f'<li><a href="{safe_att}">{safe_att}</a></li>')
        html_parts.append("</ul></div>")

    html_parts.append("</div>")

    # email HTML content
    full_html = f"""
        <style>
            .email-container {{
                max-width: 800px;margin: 0 auto;background: white;border-radius: 8px;box-shadow: 0 2px 10px rgba(0,0,0,0.1);overflow: hidden;
                .email-header {{background: #f0f0f0;padding: 20px;border-bottom: 1px solid #ddd;}}
                .email-header h2 {{margin-top: 0;color: #333;}}
                .email-body {{padding: 20px;line-height: 1.6;}}
                .attachments {{margin-top: 20px;padding: 15px;background: #f9f9f9;border-radius: 4px;}}
                img {{max-width: 100%;height: auto;}}
                blockquote {{border-left: 3px solid #ccc;margin: 10px 0;padding-left: 10px;color: #666;}}
            }}
        </style>
        <div class="email-container">
            {"".join(html_parts)}
        </div>
    """

    return full_html


def extract_email_body(msg) -> str:
    """Extract the email body (HTML or plain text)"""
    body = ""

    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            content_disposition = str(part.get("Content-Disposition", ""))

            # skip attachments
            if "attachment" in content_disposition:
                continue

            if content_type == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    body = payload.decode(
                        part.get_content_charset() or "utf-8", errors="ignore"
                    )
                    break
            elif content_type == "text/plain" and not body:
                payload = part.get_payload(decode=True)
                if payload:
                    text = payload.decode(
                        part.get_content_charset() or "utf-8", errors="ignore"
                    )
                    # Convert plain text to HTML
                    body = f"<pre>{html.escape(text)}</pre>"
    else:
        # Non-multipart emails
        content_type = msg.get_content_type()
        payload = msg.get_payload(decode=True)
        if payload:
            if content_type == "text/html":
                body = payload.decode(
                    msg.get_content_charset() or "utf-8", errors="ignore"
                )
            else:
                text = payload.decode(
                    msg.get_content_charset() or "utf-8", errors="ignore"
                )
                body = f"<pre>{html.escape(text)}</pre>"

    return body or "<p>no content</p>"


def extract_attachments(msg, handle_asset: Callable[[bytes, str], str] | None):
    """Extract attachments"""
    attachments: list[str] = []

    for part in msg.walk():
        content_disposition = str(part.get("Content-Disposition", ""))

        if "attachment" in content_disposition:
            filename = part.get_filename()
            if filename:
                payload = part.get_payload(decode=True)
                if payload and callable(handle_asset):
                    att_url = handle_asset(payload, filename)
                    attachments.append(att_url)

    return attachments


class EmlConverter(BaseConverter):
    """Convert eml content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        """No dependence on third-party libraries"""
        return True

    @property
    def mime_types(self) -> list[str]:
        return ["message/rfc822"]

    @property
    def suffixes(self) -> list[str]:
        return [".eml"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        handle_asset = output_info.handle_asset if output_info else None

        try:
            msg = BytesParser(policy=policy.default).parse(input_stream)

            html_content = eml_to_html(msg, handle_asset)
            return ConversionResult(
                content=html_content,
            )
        except Exception as e:
            raise ConversionFailedError(f"Converter eml error: {e}") from e
