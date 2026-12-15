import base64
import ipaddress
import logging
import mimetypes
import socket
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


def looks_like_path(s: str) -> bool:
    """Heuristic: does *s* look like a filesystem path rather than prose?

    An existing path always counts. Otherwise the string must be free of
    whitespace/markup characters and carry a drive, be absolute, or end in
    a file suffix. This stops plain text such as ``"# title <b>a/b</b>"``
    (which contains ``/``) from being mistaken for a local file, while
    still routing ``"report.pdf"`` / ``"data/report.pdf"`` to the loader.
    """
    from pathlib import Path, PurePath

    if not s:
        return False
    try:
        if Path(s).exists():
            return True
    except (OSError, ValueError):
        pass

    if any(ch.isspace() or ord(ch) < 32 for ch in s):
        return False
    if any(ch in s for ch in '<>"'):
        return False

    p = PurePath(s)
    return bool(p.drive) or p.is_absolute() or bool(p.suffix)


class URIHelper:
    """URI tools"""

    LOCAL_SCHEMES = {"file"}
    DATA_URI = {"data"}
    HTTP_SCHEMES = {"http", "https"}
    WS_SCHEMES = {"ws", "wss"}
    FTP_SCHEMES = {"ftp", "ftps"}
    NETWORK_SCHEMES = {
        "http",
        "https",
        "ftp",
        "ftps",
        "ws",
        "wss",
    }
    LOCAL_HOSTNAMES = {
        "localhost",
        "localhost.localdomain",
        "local",
        "127.0.0.1",
        "::1",
    }

    @classmethod
    def classify(cls, uri: str):
        """
        Returns: 'LOCAL_SCHEMES', 'DATA_URI', 'LOCAL_HOSTNAMES', 'STRING', 'remote', 'invalid'
        """
        try:
            parsed = urlparse(uri)

            # local file
            if parsed.scheme in cls.LOCAL_SCHEMES:
                return "LOCAL_SCHEMES"

            # none
            if not parsed.scheme:
                if looks_like_path(uri):
                    return "LOCAL_SCHEMES"
                # as string
                return 'STRING'

            # data: Actually stored in memory
            if parsed.scheme in cls.DATA_URI:
                return "DATA_URI"

            if parsed.scheme in cls.HTTP_SCHEMES:
                return "HTTP_SCHEMES"

            if parsed.scheme in cls.WS_SCHEMES:
                return "WS_SCHEMES"

            if parsed.scheme in cls.FTP_SCHEMES:
                return "FTP_SCHEMES"

            # network protocol
            if parsed.scheme in cls.NETWORK_SCHEMES:
                if not parsed.hostname:
                    return "invalid"

                if cls._is_local_network(parsed.hostname):
                    return "LOCAL_HOSTNAMES"
                return "remote"

            return "remote"

        except Exception as e:
            logger.warning("URI classification failed for %r: %s", uri, e)
            return "invalid"

    @classmethod
    def _is_local_network(cls, hostname):
        """Check if a hostname/IP is not a public (globally routable) address.

        Covers loopback, RFC1918 private ranges, link-local (including
        the cloud metadata address 169.254.169.254), CGNAT and reserved
        ranges via ``not ip.is_global``. Note: for domain names this
        resolves DNS at check time, so it cannot fully prevent DNS
        rebinding between check and connect.
        """
        # Known local hostname
        if hostname in cls.LOCAL_HOSTNAMES:
            return True

        # IP address check
        try:
            ip = ipaddress.ip_address(hostname)
            return not ip.is_global
        except ValueError:
            # Domain name resolution
            try:
                ips = socket.gethostbyname_ex(hostname)[2]
                for ip_str in ips:
                    ip = ipaddress.ip_address(ip_str)
                    if not ip.is_global:
                        return True
            except Exception as e:
                logger.debug("Host resolution failed for %s: %s", hostname, e)
                pass

        return False

    @classmethod
    def is_private_network_uri(cls, uri: str) -> bool:
        """True if *uri* is a network URI pointing at a non-public address."""
        try:
            parsed = urlparse(uri)
        except Exception:
            return False
        if parsed.scheme not in cls.NETWORK_SCHEMES or not parsed.hostname:
            return False
        return cls._is_local_network(parsed.hostname)

    @classmethod
    def is_local(cls, uri: str) -> bool:
        """local file"""
        return cls.classify(uri) == "LOCAL_SCHEMES"

    @classmethod
    def is_string(cls, uri: str) -> bool:
        """as string"""
        return cls.classify(uri) == "STRING"

    @classmethod
    def is_data_uri(cls, uri: str) -> bool:
        """data:"""
        return cls.classify(uri) == "DATA_URI"

    @classmethod
    def is_http(cls, uri: str) -> bool:
        """http: https:"""
        return cls.classify(uri) == "HTTP_SCHEMES"

    @classmethod
    def is_ws(cls, uri: str) -> bool:
        """websocket"""
        return cls.classify(uri) == "WS_SCHEMES"

    @classmethod
    def is_ftp(cls, uri: str) -> bool:
        """ftp"""
        return cls.classify(uri) == "FTP_SCHEMES"


def parse_data_uri(data_uri: str) -> tuple[bytes, str, str | None, str | None]:
    """
    parse data URI
    Returns: tuple(data, mime_type, extension, encoding)
    """
    if not data_uri.startswith("data:"):
        raise ValueError("Not a data URI")

    # Separate header and data
    header, data = data_uri[5:].split(",", 1)

    # Parse parameters
    mime_type = "text/plain"
    encoding = None
    is_base64 = False

    if ";" in header:
        parts = header.split(";")
        mime_type = parts[0] or mime_type

        for part in parts[1:]:
            if part == "base64":
                is_base64 = True
            elif part.startswith("charset="):
                encoding = part[8:]
    else:
        mime_type = header or mime_type

    # decode data
    if is_base64:
        decoded_data = base64.b64decode(data)
    else:
        from urllib.parse import unquote

        decoded_data = unquote(data).encode("utf-8")

    extension = mimetypes.guess_extension(mime_type)

    return decoded_data, mime_type, extension, encoding
