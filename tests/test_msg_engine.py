"""MSG engine/converter tests using a fake in-memory OLE store.

A real .msg file is an OLE/CFB container; olefile itself is upstream's
concern, so these tests fake the small olefile surface MSGParser uses
(exists/openstream/listdir) and verify property decoding, recipients,
attachments, and the converter's escaping/HTML handling.
"""

import io
import struct
from datetime import datetime
from pathlib import Path

from toa.engines._msg import MSGParser, PropertyType


def u16(text: str) -> bytes:
    return text.encode("utf-16-le") + b"\x00\x00"


def filetime(dt: datetime) -> bytes:
    intervals = int((dt - datetime(1601, 1, 1)).total_seconds() * 10_000_000)
    return struct.pack("<q", intervals)


class FakeOle:
    def __init__(self, streams=None, entries=None):
        self._streams = dict(streams or {})
        self._entries = entries or []
        self.closed = False

    def exists(self, name: str) -> bool:
        if name in self._streams:
            return True
        prefix = name.rstrip("/") + "/"
        if any(key.startswith(prefix) for key in self._streams):
            return True
        return any("/".join(entry) == name or entry[0] == name for entry in self._entries)

    def openstream(self, name: str) -> io.BytesIO:
        return io.BytesIO(self._streams[name])

    def listdir(self, storage=None):
        entries = self._entries
        if storage:
            entries = [e for e in entries if len(e) >= 2 and e[0] == storage]
        return entries

    def close(self):
        self.closed = True


def make_parser(streams=None, entries=None, handle_asset=None) -> MSGParser:
    parser = MSGParser("unused.msg", handle_asset)
    parser.ole = FakeOle(streams, entries)
    return parser


def test_subject_sender_and_body_text_decoding():
    parser = make_parser(
        {
            "__substg1.0_0037001F": u16("Hello <World>"),
            "__substg1.0_0C1F001F": u16("Alice"),
            "__substg1.0_0C1A001F": u16("alice@example.com"),
            "__substg1.0_1000001F": u16("Body text"),
        }
    )
    assert parser.get_subject() == "Hello <World>"
    assert parser.get_sender() == "Alice"
    assert parser.get_sender_email() == "alice@example.com"
    assert parser.get_sender_full() == "Alice <alice@example.com>"
    assert parser.get_body_text() == "Body text"


def test_missing_properties_fall_back():
    parser = make_parser({})
    assert parser.get_subject() == "No topic"
    assert parser.get_sender_full() == ""
    assert parser.get_body_text() == ""
    assert parser.get_message_class() == "IPM.Note"
    assert parser.get_importance() == 1


def test_sender_full_email_only():
    parser = make_parser({"__substg1.0_0C1A001F": u16("only@example.com")})
    assert parser.get_sender_full() == "only@example.com"


def test_string8_property_decoding():
    parser = make_parser({"__substg1.0_3001001E": "Café user\x00".encode("cp1252")})
    assert parser.get_property("3001", PropertyType.PT_STRING8) == "Café user"


def test_long_property_and_cache_key_includes_type():
    parser = make_parser(
        {
            "__substg1.0_00170003": struct.pack("<I", 2),
            "__substg1.0_0017001F": u16("not importance"),
        }
    )
    assert parser.get_importance() == 2
    # Same prop id as unicode must not collide with the cached long value.
    assert parser.get_property("0017", PropertyType.PT_UNICODE) == "not importance"


def test_dates_decode_filetime():
    sent = datetime(2024, 1, 15, 12, 30, 0)
    received = datetime(2024, 1, 15, 12, 31, 5)
    parser = make_parser(
        {
            "__substg1.0_00390040": filetime(sent),
            "__substg1.0_0E060040": filetime(received),
            # Subject stream shares the old 0037 id space and must not leak in.
            "__substg1.0_0037001F": u16("A subject"),
        }
    )
    assert parser.get_date() == sent
    assert parser.get_received_date() == received


def test_body_html_from_standard_1013_binary_stream():
    parser = make_parser({"__substg1.0_10130102": b"<p>Standard HTML</p>"})
    assert parser.get_body_html() == "<p>Standard HTML</p>"


def test_body_html_legacy_0809_fallback():
    parser = make_parser({"__substg1.0_0809011F": u16("<p>Legacy HTML</p>")})
    assert parser.get_body_html() == "<p>Legacy HTML</p>"


def test_body_rtf_binary():
    parser = make_parser({"__substg1.0_10090102": b"{\\rtf1 data}"})
    assert parser.get_body_rtf() == b"{\\rtf1 data}"


def _recipient_streams(storage: str, type_code: int, name: str, email: str) -> dict:
    base = f"__recip_version1.0/{storage}"
    return {
        f"{base}/__substg1.0_0C150003": struct.pack("<I", type_code),
        f"{base}/__substg1.0_3001001F": u16(name),
        f"{base}/__substg1.0_3003001F": u16(email),
    }


def test_parse_recipients_sorted_and_typed():
    streams = {}
    # CC listed first in storage order; results must sort TO before CC.
    streams.update(_recipient_streams("__recip_version1.0_#00000001", 2, "Carol", "carol@x"))
    streams.update(_recipient_streams("__recip_version1.0_#00000000", 1, "Bob", "bob@x"))
    entries = [
        ["__recip_version1.0", "__recip_version1.0_#00000001"],
        ["__recip_version1.0", "__recip_version1.0_#00000000"],
    ]
    parser = make_parser(streams, entries)

    recipients = parser.parse_recipients()
    assert [r.type for r in recipients] == ["TO", "CC"]
    assert recipients[0].display_name == "Bob"
    assert recipients[0].email_address == "bob@x"
    assert recipients[1].display_name == "Carol"
    # Cached on second call.
    assert parser.parse_recipients() is recipients


def test_recipient_without_type_is_skipped():
    base = "__recip_version1.0/__recip_version1.0_#00000000"
    streams = {f"{base}/__substg1.0_3001001F": u16("NoType")}
    entries = [["__recip_version1.0", "__recip_version1.0_#00000000"]]
    parser = make_parser(streams, entries)
    assert parser.parse_recipients() == []


def test_parse_attachments_and_handle_asset_called_once():
    calls = []

    def handle_asset(data, filename):
        calls.append((data, filename))
        return f"/files/{filename}"

    base = "__attach_version1.0/__attach_version1.0_#00000000"
    streams = {
        f"{base}/__substg1.0_3704001F": u16("notes.txt"),
        f"{base}/__substg1.0_37010102": b"file-bytes",
    }
    entries = [["__attach_version1.0", "__attach_version1.0_#00000000"]]
    parser = make_parser(streams, entries, handle_asset)

    attachments = parser.parse_attachments()
    assert len(attachments) == 1
    assert attachments[0].filename == "notes.txt"
    assert attachments[0].data == b"file-bytes"
    assert attachments[0].size == len(b"file-bytes")
    assert calls == [(b"file-bytes", "notes.txt")]

    parser.parse_attachments()
    assert len(calls) == 1  # cached; handle_asset not re-invoked


def test_no_attachment_storage():
    assert make_parser({}).parse_attachments() == []


def test_save_attachment(tmp_path):
    from toa.engines._msg import Attachment

    att = Attachment(filename="a.txt", data=b"data")
    assert MSGParser.save_attachment(att, tmp_path) is True
    assert (tmp_path / "a.txt").read_bytes() == b"data"
    assert MSGParser.save_attachment(Attachment(filename="x"), tmp_path) is False


def test_to_dict_smoke():
    parser = make_parser({"__substg1.0_0037001F": u16("S")})
    result = parser.to_dict()
    assert result["subject"] == "S"
    assert result["recipients"] == []
    assert result["attachments"] == []


# ---------------------------------------------------------------------------
# Converter level (MSGParser replaced by a fake)
# ---------------------------------------------------------------------------


class _FakeMsgParser:
    html_body = ""
    instance_paths: list[str] = []

    def __init__(self, path, handle_asset=None):
        self.path = str(path)
        type(self).instance_paths.append(self.path)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_subject(self):
        return "<script>subject</script>"

    def get_sender_full(self):
        return "Evil <script> <evil@example.com>"

    def get_date(self):
        return datetime(2024, 1, 15, 12, 30, 0)

    def get_body_html(self):
        return type(self).html_body

    def get_body_text(self):
        return "plain <script>body</script>"

    def parse_attachments(self):
        from toa.engines._msg import Attachment

        return [Attachment(filename="<script>att.txt", size=3)]


def test_converter_escapes_metadata_and_text_body(monkeypatch):
    from toa.converters._msg import MsgConverter
    from toa.utils import InputInfo

    _FakeMsgParser.html_body = ""
    _FakeMsgParser.instance_paths = []
    monkeypatch.setattr("toa.converters._msg.MSGParser", _FakeMsgParser)

    result = MsgConverter().convert(
        io.BytesIO(b"fake-msg-bytes"), InputInfo(extension=".msg")
    )
    assert "<script>subject</script>" not in result.content
    assert "&lt;script&gt;subject&lt;/script&gt;" in result.content
    assert "<script>body</script>" not in result.content
    assert "&lt;script&gt;att.txt" in result.content
    # The temporary file written for the parser is cleaned up.
    assert _FakeMsgParser.instance_paths
    assert not Path(_FakeMsgParser.instance_paths[0]).exists()


def test_converter_passes_html_body_through(monkeypatch):
    from toa.converters._msg import MsgConverter
    from toa.utils import InputInfo

    _FakeMsgParser.html_body = "<p>rich <b>html</b> body</p>"
    monkeypatch.setattr("toa.converters._msg.MSGParser", _FakeMsgParser)

    result = MsgConverter().convert(
        io.BytesIO(b"fake-msg-bytes"), InputInfo(extension=".msg")
    )
    assert "<p>rich <b>html</b> body</p>" in result.content
