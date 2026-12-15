import logging
import struct
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import IntEnum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

try:
    import olefile

    _olefile_available = True
except ImportError:
    _olefile_available = False


class RecipientType(IntEnum):
    """Recipient type enumeration"""

    TO = 0x00000001  # Main recipient
    CC = 0x00000002  # CC
    BCC = 0x00000003  # Bcc


class RecipientProperty:
    """Recipient attribute tags (MAPI attributes)"""

    # Recipient attributes
    RECIP_TYPE = 0x0C15  # Recipient type (PT_LONG)
    DISPLAY_NAME = 0x3001  # Display name (PT_STRING8)
    ADDR_TYPE = 0x3002  # Address type (PT_STRING8) - SMTP, EX, etc.
    EMAIL_ADDRESS = 0x3003  # Email address (PT_STRING8)
    ENTRY_ID = 0x0FFF  # Entry ID (PT_BINARY)
    SEARCH_KEY = 0x300B  # Search key (PT_BINARY)
    SEND_RICH_INFO = 0x3A40  # Whether to send RTF (PT_BOOLEAN)

    # Recipient attributes (attributes in the __recip_version1.0 stream)
    RECIPIENT_FLAGS = 0x5D15  # Recipient flags
    DISPLAY_TYPE = 0x3900  # Display type
    OBJECT_TYPE = 0x370E  # Object type


class Recipient:
    """Recipient"""

    def __init__(self):
        self.type: str = "TO"  # TO, CC, BCC
        self.type_code: int = 0x01  # primitive type code
        self.display_name: str = ""  # display name
        self.email_address: str = ""  # email address
        self.address_type: str = ""  # Address type (SMTP/EX)
        self.entry_id: bytes = b""  # Entry ID
        self.search_key: bytes = b""  # search key

    def __repr__(self):
        return f"Recipient({self.type}, {self.display_name} <{self.email_address}>)"


class PropertyType(IntEnum):
    """MAPI"""

    PT_UNSPECIFIED = 0x0000
    PT_NULL = 0x0001
    PT_I2 = 0x0002
    PT_LONG = 0x0003
    PT_FLOAT = 0x0004
    PT_DOUBLE = 0x0005
    PT_CURRENCY = 0x0006
    PT_APPTIME = 0x0007
    PT_ERROR = 0x000A
    PT_BOOLEAN = 0x000B
    PT_OBJECT = 0x000D
    PT_I8 = 0x0014
    PT_STRING8 = 0x001E
    PT_UNICODE = 0x001F
    PT_SYSTIME = 0x0040
    PT_CLSID = 0x0048
    PT_BINARY = 0x0102


@dataclass
class Attachment:
    """Attachment info"""

    filename: str = ""
    long_filename: str = ""
    data: bytes | None = None
    size: int = 0
    mime_type: str = ""


class MSGParser:
    PROPERTY_STREAMS = {
        # basic properties
        "subject": "0037",  # Requires prefix
        "sender_name": "0C1F",  # Sender name
        "sender_email": "0C1A",  # Sender email address
        "sender_smtp": "5D01",  # SMTP address
        "to": "0076",  # Primary recipient
        "cc": "0077",  # CC
        "bcc": "0078",  # BCC
        "date": "0039",  # Client submit time (PT_SYSTIME)
        "received_date": "0E06",  # Message delivery time (PT_SYSTIME)
        "importance": "0017",  # Importance
        "priority": "0026",  # Priority
        "body_text": "1000",  # Plain text body
        "body_html": "1013",  # HTML body (PT_BINARY)
        "body_rtf": "1009",  # RTF body
        "conversation_topic": "0070",  # Conversation topic
        "message_class": "001A",  # Message class
        "entry_id": "0FFF",  # Entry ID
    }

    # type suffix
    TYPE_SUFFIX = {
        PropertyType.PT_UNICODE: "001F",  # str (Unicode)
        PropertyType.PT_STRING8: "001E",  # str (ANSI)
        PropertyType.PT_SYSTIME: "0040",  # time
        PropertyType.PT_LONG: "0003",  # int
        PropertyType.PT_BOOLEAN: "000B",  # bool
        PropertyType.PT_BINARY: "0102",  # Binary data
    }

    def __init__(
        self, filepath: str, handle_asset: Callable[[bytes, str], str] | None = None
    ):
        self.filepath = filepath
        self.ole = None
        self._attachments = None
        self._recipients = None
        self._properties: dict[tuple[str, int], Any] = {}

        # Process static resource files other than HTML and return the processed resource address. Parameters are file data, filename.
        self.handle_asset: Callable[[bytes, str], str] | None = handle_asset

    @classmethod
    def is_available(cls) -> bool:
        return _olefile_available

    def open(self):
        """open MSG file"""
        if not self.ole:
            self.ole = olefile.OleFileIO(self.filepath)
        return self

    def close(self):
        """close MSG file"""
        if self.ole:
            self.ole.close()
            self.ole = None

    def __enter__(self):
        return self.open()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def _get_stream_name(
        self, prop_id: str, prop_type: PropertyType = PropertyType.PT_UNICODE
    ) -> str:
        """Get the standard Stream name"""
        type_suffix = self.TYPE_SUFFIX.get(prop_type, "001F")
        return f"__substg1.0_{prop_id}{type_suffix}"

    def _read_stream(self, stream_name: str) -> bytes | None:
        """Reading Stream data"""
        if self.ole and self.ole.exists(stream_name):
            try:
                return self.ole.openstream(stream_name).read()
            except Exception as e:
                logger.warning(f"Reading stream {stream_name} failed: {e}")
        return None

    @classmethod
    def _decode_string(cls, data: bytes, is_unicode: bool = True) -> str:
        """Decode string data"""
        if not data:
            return ""
        try:
            if is_unicode:
                # UTF-16 LE The encoding may end with null.
                decoded = data.decode("utf-16-le", errors="ignore")
                return decoded.rstrip("\x00")
            else:
                # ANSI encoding, using the system default encoding.
                return data.decode("cp1252", errors="ignore").rstrip("\x00")
        except Exception as e:
            logger.warning(f"String decoding failed: {e}")
            return ""

    @classmethod
    def _decode_date(cls, data: bytes) -> datetime | None:
        """Decode a PT_SYSTIME value: a FILETIME (100-ns intervals since 1601-01-01)."""
        if not data or len(data) < 8:
            return None
        try:
            intervals = struct.unpack("<q", data[:8])[0]
            return datetime(1601, 1, 1) + timedelta(microseconds=intervals // 10)
        except Exception as e:
            logger.warning(f"Date decoding failed: {e}")
            return None

    def get_property(
        self, prop_id: str, prop_type: PropertyType = PropertyType.PT_UNICODE
    ) -> Any:
        """Get the value of a specified attribute"""
        # Key includes the type: the same prop id may be requested as
        # different types and must not collide in the cache.
        cache_key = (prop_id, int(prop_type))
        if cache_key in self._properties:
            return self._properties[cache_key]

        stream_name = self._get_stream_name(prop_id, prop_type)
        data: Any = self._read_stream(stream_name)

        if not data:
            return None

        value = None
        if prop_type in (PropertyType.PT_UNICODE, PropertyType.PT_STRING8):
            value = self._decode_string(data, prop_type == PropertyType.PT_UNICODE)
        elif prop_type == PropertyType.PT_SYSTIME:
            value = self._decode_date(data)  # type: ignore
        elif prop_type == PropertyType.PT_LONG:
            if len(data) >= 4:
                value = struct.unpack("<I", data[:4])[0]
        elif prop_type == PropertyType.PT_BOOLEAN:
            if len(data) >= 1:
                value = bool(data[0])  # type: ignore
        elif prop_type == PropertyType.PT_BINARY:
            value = data
        else:
            value = data

        self._properties[cache_key] = value
        return value

    # ========== Convenience method ==========

    def get_subject(self) -> str:
        """Get topic"""
        return self.get_property("0037") or "No topic"

    def get_sender(self) -> str:
        """Get sender name"""
        return self.get_property("0C1F") or ""

    def get_sender_email(self) -> str:
        """Get sender's email address"""
        return self.get_property("0C1A") or ""

    def get_sender_full(self) -> str:
        """Get complete sender information"""
        name = self.get_sender()
        email = self.get_sender_email()
        if name and email:
            return f"{name} <{email}>"
        return email or name or ""

    def get_date(self) -> datetime | None:
        """Get the sending date (PR_CLIENT_SUBMIT_TIME 0x0039)"""
        return self.get_property("0039", PropertyType.PT_SYSTIME)

    def get_received_date(self) -> datetime | None:
        """Get received date (PR_MESSAGE_DELIVERY_TIME 0x0E06)"""
        return self.get_property("0E06", PropertyType.PT_SYSTIME)

    def get_body_text(self) -> str:
        """Get plain text body"""
        return self.get_property("1000") or ""

    def get_body_html(self) -> str:
        """Get HTML content"""
        if not self.ole:
            return ""

        # Standard location: PidTagBodyHtml 0x1013 PT_BINARY.
        raw = self.get_property("1013", PropertyType.PT_BINARY)
        if raw:
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                return raw.decode("cp1252", errors="ignore")

        # Legacy locations tried by earlier versions.
        html = self.get_property("0809")
        if not html and self.ole.exists("__substg1.0_0809011F"):
            data = self._read_stream("__substg1.0_0809011F")
            if data:
                html = self._decode_string(data)
        return html or ""

    def get_body_rtf(self) -> bytes | None:
        """Get RTF content"""
        return self.get_property("1009", PropertyType.PT_BINARY)

    def get_importance(self) -> int:
        """Assign importance (0=low, 1=average, 2=high)"""
        return self.get_property("0017", PropertyType.PT_LONG) or 1

    def get_message_class(self) -> str:
        """Get email type"""
        return self.get_property("001A") or "IPM.Note"

    def parse_recipients(self) -> list[Recipient]:
        """Parse recipient information"""
        if self._recipients is not None:
            return self._recipients

        recipients: list[Recipient] = []

        # Check if recipient storage exists
        if not self.ole or not self.ole.exists("__recip_version1.0"):
            return recipients

        try:
            # Retrieve all entries in the recipient directory
            for entry in self.ole.listdir():
                if len(entry) >= 2 and entry[0] == "__recip_version1.0":
                    recip_storage_name = entry[1]
                    if recip_storage_name.startswith("__recip_version1.0_"):
                        recip = self._parse_recipient_entry(
                            f"__recip_version1.0/{recip_storage_name}", self.ole
                        )
                        if recip:
                            recipients.append(recip)
        except Exception as e:
            logger.warning(f"Recipient parsing failed: {e}")

        type_order = {"TO": 0, "CC": 1, "BCC": 2}
        recipients.sort(key=lambda x: type_order.get(x.type, 3))

        self._recipients = recipients
        return recipients

    def _parse_recipient_entry(self, entry_path: str, storage) -> Recipient | None:
        """
        Parsing a single recipient entry

        Args:
            entry_path: Path to recipient entry，like "__recip_version1.0_0"
            storage: OLE storage objects (such as those obtained from OleFileIO)

        Returns:
            A Recipient object or None
        """
        try:
            recip = Recipient()

            # Analyze recipient type required
            recip_type_prop = f"{entry_path}/__substg1.0_0C150003"
            if storage.exists(recip_type_prop):
                data = storage.openstream(recip_type_prop).read()
                if len(data) >= 4:
                    recip_type_code = struct.unpack("<I", data[:4])[0]
                    recip.type_code = recip_type_code

                    if recip_type_code == RecipientType.TO:
                        recip.type = "TO"
                    elif recip_type_code == RecipientType.CC:
                        recip.type = "CC"
                    elif recip_type_code == RecipientType.BCC:
                        recip.type = "BCC"
                    else:
                        recip.type = f"UNKNOWN({recip_type_code})"
                        logger.warning(f"Unknown recipient type: {recip_type_code}")
            else:
                logger.warning(f"Missing recipient type in {entry_path}")
                return None

            # Parse display name
            display_props = [
                (f"{entry_path}/__substg1.0_3001001F", True),  # PT_UNICODE
                (f"{entry_path}/__substg1.0_3001001E", False),  # PT_STRING8
            ]
            for prop_path, is_unicode in display_props:
                if storage.exists(prop_path):
                    data = storage.openstream(prop_path).read()
                    recip.display_name = self._decode_string(data, is_unicode)
                    break

            # Parse email address
            email_props = [
                (f"{entry_path}/__substg1.0_3003001F", True),
                (f"{entry_path}/__substg1.0_3003001E", False),
            ]
            for prop_path, is_unicode in email_props:
                if storage.exists(prop_path):
                    data = storage.openstream(prop_path).read()
                    recip.email_address = self._decode_string(data, is_unicode)
                    break

            return recip

        except Exception as e:
            logger.warning(f"Failed to parse recipient entry {entry_path}: {e}")
            return None

    def parse_attachments(self) -> list[Attachment]:
        """Parse attachment information"""
        if self._attachments is not None:
            return self._attachments

        attachments: list[Attachment] = []

        if not self.ole or not self.ole.exists("__attach_version1.0"):
            return attachments

        try:
            # Get attachment directory
            attach_dir = self.ole.listdir("__attach_version1.0")

            for item in attach_dir:
                if len(item) > 1:
                    attach_name = item[1]
                    if attach_name.startswith("__attach"):
                        attach = self._parse_attachment_entry(
                            f"__attach_version1.0/{attach_name}"
                        )
                        if attach:
                            attachments.append(attach)
        except Exception as e:
            logger.warning(f"Failed to parse attachment: {e}")

        self._attachments = attachments

        # save attachments
        if callable(self.handle_asset):
            for attachment in self._attachments:
                filename = attachment.long_filename or attachment.filename or "unnamed"
                self.handle_asset(attachment.data, filename)

        return attachments

    def _parse_attachment_entry(self, entry_path: str) -> Attachment | None:
        """Parsing a single attachment entry"""
        try:
            if not self.ole:
                return None

            attach = Attachment()

            # Read attachment attribute stream
            # Attachment names are usually stored in `__attach_version1.0/__attach/__substg1.0_3704001F`
            # Attachment data is stored in `__attach_version1.0/__attach/__substg1.0_37010102`

            # Simplified processing: Directly search for relevant streams
            if self.ole.exists(f"{entry_path}/__substg1.0_3704001F"):
                data = self.ole.openstream(f"{entry_path}/__substg1.0_3704001F").read()
                attach.filename = self._decode_string(data)
                attach.long_filename = attach.filename

            if self.ole.exists(f"{entry_path}/__substg1.0_3701001F"):
                data = self.ole.openstream(f"{entry_path}/__substg1.0_3701001F").read()
                attach.long_filename = self._decode_string(data)

            # Read attachment data
            if self.ole.exists(f"{entry_path}/__substg1.0_37010102"):
                data = self.ole.openstream(f"{entry_path}/__substg1.0_37010102").read()
                attach.data = data
                attach.size = len(data)

            return attach
        except Exception as e:
            logger.warning(f"Failed to parse attachment entries: {e}")
            return None

    @classmethod
    def save_attachment(cls, attachment: Attachment, output_path: Path) -> bool:
        """Save attachment to file"""
        if not attachment.data:
            return False

        filename = attachment.long_filename or attachment.filename or "unnamed"
        output_file = output_path / filename

        try:
            output_file.write_bytes(attachment.data)
            return True
        except Exception as e:
            logger.error(f"Failed to save attachment {filename}: {e}")
            return False

    def get_conversation_topic(self) -> str:
        """Get conversation topic"""
        return self.get_property("0070") or self.get_subject()

    def to_dict(self) -> dict[str, Any]:
        """Convert to dict"""
        return {
            "subject": self.get_subject(),
            "sender": self.get_sender_full(),
            "from_name": self.get_sender(),
            "from_email": self.get_sender_email(),
            "date": self.get_date(),
            "received_date": self.get_received_date(),
            "body_text": self.get_body_text(),
            "body_html": self.get_body_html(),
            "importance": self.get_importance(),
            "message_class": self.get_message_class(),
            "conversation_topic": self.get_conversation_topic(),
            "recipients": self.parse_recipients(),
            "attachments": [a.filename for a in self.parse_attachments()],
        }
