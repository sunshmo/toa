import os
import re
from urllib.parse import urlparse

import httpx

from ..utils import InputInfo


def get_http_stream(uri: str, **kwargs) -> httpx.Response:
    """get HTTP/HTTPS stream"""

    # request config
    timeout = kwargs.get("timeout", 30)
    headers = kwargs.get("headers", {})

    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(uri, headers=headers)

            response.raise_for_status()  # Check HTTP errors

            return response

    except httpx.HTTPStatusError as e:
        raise Exception(f"HTTP error {e.response.status_code}: {e}") from e
    except httpx.TimeoutException as e:
        raise Exception(f"Request timeout: {e}") from e
    except Exception as e:
        raise Exception(f"Request error: {e}") from e


def get_response_stream_info(
    response: httpx.Response, excepted_stream_info: InputInfo | None
) -> "InputInfo":
    if excepted_stream_info and not excepted_stream_info.is_empty:
        return excepted_stream_info

    mimetype: str | None = None
    encoding: str | None = None

    # from Content-Type get mime type
    if "content-type" in response.headers:
        content_type = response.headers["content-type"]
        parts = content_type.split(";")
        mimetype = parts.pop(0).strip()
        for part in parts:
            if part.strip().startswith("charset="):
                _charset = part.split("=")[1].strip()
                if len(_charset) > 0:
                    encoding = _charset

    # from Content-Disposition get file info
    filename: str | None = None
    extension: str | None = None

    if "content-disposition" in response.headers:
        content_disposition = response.headers["content-disposition"]
        m = re.search(r"filename=([^;]+)", content_disposition)
        if m:
            filename = m.group(1).strip("\"'")
            _, _extension = os.path.splitext(filename)
            if len(_extension) > 0:
                extension = _extension

    # If there is no filename yet, try to get it from the URL.
    if filename is None:
        parsed_url = urlparse(str(response.url))
        _, _extension = os.path.splitext(parsed_url.path)
        if len(_extension) > 0:  # Looks like this might be a file!
            filename = os.path.basename(parsed_url.path)
            extension = _extension

    input_info = InputInfo(
        mime_type=mimetype,
        encoding=encoding,
        extension=extension,
    )
    return input_info
