"""Converter output-safety tests: markup injection must be escaped."""

import io

import pytest

from toa import InputInfo, Toa


@pytest.fixture()
def toa() -> Toa:
    return Toa()


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------


def test_json_dict_escapes_keys_and_values(toa):
    result = toa.convert(
        io.BytesIO(b'{"<script>alert(1)</script>": "<img src=x onerror=alert(2)>"}'),
        InputInfo(extension=".json"),
    )
    assert "<script>alert(1)</script>" not in result.content
    assert "<img src=x" not in result.content
    assert "&lt;script&gt;" in result.content


def test_json_array_is_a_table(toa):
    result = toa.convert(
        io.BytesIO(b'[{"a": 1, "b": "x"}, {"a": 2, "c": true}]'),
        InputInfo(extension=".json"),
    )
    assert "<th>a</th>" in result.content
    assert "<th>c</th>" in result.content  # union of keys, not just first row
    assert "<td>2</td>" in result.content


def test_json_scalar_and_nested_values(toa):
    result = toa.convert(io.BytesIO(b"42"), InputInfo(extension=".json"))
    assert "<td>42</td>" in result.content

    result = toa.convert(
        io.BytesIO(b'{"nested": {"k": "<v>"}}'), InputInfo(extension=".json")
    )
    assert "<v>" not in result.content


def test_jsonl_headers_are_union(toa):
    result = toa.convert(
        io.BytesIO(b'{"a": 1}\n{"b": 2}\n'), InputInfo(extension=".jsonl")
    )
    assert "<th>a</th>" in result.content
    assert "<th>b</th>" in result.content


# ---------------------------------------------------------------------------
# XML
# ---------------------------------------------------------------------------


def test_xml_tree_view_rendered_and_escaped(toa):
    payload = (
        b'<root><node attr="&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt;">'
        b"hello&lt;script&gt;evil&lt;/script&gt;</node></root>"
    )
    result = toa.convert(io.BytesIO(payload), InputInfo(extension=".xml"))
    assert 'class="xml-root"' in result.content
    assert "hello" in result.content
    assert "<script>alert(1)</script>" not in result.content


def test_xml_table_mode():
    from toa.engines import XMLToHTMLHandler

    html = XMLToHTMLHandler.parse(
        io.BytesIO(b"<root><item>1</item><item>2</item></root>"), mode="table"
    )
    assert "<table>" in html
    assert "<td>1</td>" in html
    assert "<td>2</td>" in html


def test_xml_parse_error_is_reported_not_raised():
    from toa.engines import XMLToHTMLHandler

    html = XMLToHTMLHandler.parse(io.BytesIO(b"<root><unclosed>"))
    assert "XML parse error" in html


# ---------------------------------------------------------------------------
# Text / Markdown / HTML
# ---------------------------------------------------------------------------


def test_plain_text_escapes_markup(toa):
    result = toa.convert(
        io.BytesIO(b"hello <script>alert(1)</script>"),
        InputInfo(extension=".txt"),
    )
    assert "<script>alert(1)</script>" not in result.content
    assert "&lt;script&gt;" in result.content


def test_markdown_renders_headings(toa):
    result = toa.convert(io.BytesIO(b"# Title"), InputInfo(extension=".md"))
    assert "<h1>Title</h1>" in result.content


def test_markdown_escapes_embedded_raw_html_by_default(toa):
    result = toa.convert(
        io.BytesIO(b"# Hi <script>alert(1)</script>"),
        InputInfo(extension=".md"),
    )
    assert "<script>alert(1)</script>" not in result.content
    assert "&lt;script&gt;" in result.content


def test_markdown_escape_html_false_restores_raw_html(toa):
    result = toa.convert(
        io.BytesIO(b"text <b>bold</b>"),
        InputInfo(extension=".md"),
        escape_html=False,
    )
    assert "<b>bold</b>" in result.content


def test_markdown_javascript_link_neutralized(toa):
    result = toa.convert(
        io.BytesIO(b"[click](javascript:alert(1))"),
        InputInfo(extension=".md"),
    )
    assert "javascript:" not in result.content


def test_audio_to_html_escapes_transcript_and_attrs():
    from toa.converters._audio import AudioConverter
    from toa.engines import SpeechText
    from toa.utils import OutputInfo

    html = AudioConverter().to_html(
        [SpeechText(text="<script>alert(1)</script>", start=0.0, end=1.0)],
        InputInfo(mime_type="audio/mpeg"),
        OutputInfo(source_url="https://ex.com/a.mp3' onerror='alert(2)"),
    )
    assert "<script>alert(1)</script>" not in html
    # The quote in the URL cannot break out of the src attribute.
    assert "onerror='alert(2)'" not in html
    assert "&#x27;" in html


def test_html_file_passes_through(toa):
    result = toa.convert(
        io.BytesIO(b"<p>already html</p>"), InputInfo(extension=".html")
    )
    assert result.content == "<p>already html</p>"


# ---------------------------------------------------------------------------
# Spreadsheet / CSV / RSS (optional dependencies)
# ---------------------------------------------------------------------------


def test_xlsx_escapes_cells(toa):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["<b>header</b>", "value"])
    ws.append(["<img src=x onerror=alert(1)>", 2])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    result = toa.convert(buf, InputInfo(extension=".xlsx"))
    assert "<img src=x" not in result.content
    assert "&lt;img" in result.content
    assert "&lt;b&gt;header&lt;/b&gt;" in result.content


def test_csv_escapes_cells_beyond_first_chunk(toa):
    pytest.importorskip("pandas")
    lines = ["a"]
    lines += [str(i) for i in range(1030)]
    lines.append("<script>bad</script>")
    payload = ("\n".join(lines)).encode()

    result = toa.convert(io.BytesIO(payload), InputInfo(extension=".csv"))
    assert "<script>bad</script>" not in result.content
    assert "&lt;script&gt;" in result.content


def test_rss_escapes_and_blocks_javascript_href(toa):
    pytest.importorskip("feedparser")
    feed = (
        b'<?xml version="1.0"?>'
        b'<rss version="2.0"><channel>'
        b"<title>Feed &lt;script&gt;f&lt;/script&gt;</title>"
        b"<link>https://example.com</link><description>d</description>"
        b"<item><title>Item</title>"
        b"<link>javascript:alert(1)</link>"
        b"<description>x</description></item>"
        b"</channel></rss>"
    )
    result = toa.convert(io.BytesIO(feed), InputInfo(extension=".rss"))
    assert "<script>" not in result.content
    assert 'href="javascript:' not in result.content
    assert 'href="#"' in result.content


# ---------------------------------------------------------------------------
# EML
# ---------------------------------------------------------------------------


def test_eml_headers_and_text_body_escaped(toa):
    raw = (
        b"From: <script>alert(1)</script>@example.com\r\n"
        b"To: victim@example.com\r\n"
        b"Subject: <b>hi</b>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"body <script>alert(2)</script> text"
    )
    result = toa.convert(io.BytesIO(raw), InputInfo(extension=".eml"))
    assert "<script>alert(1)</script>" not in result.content
    assert "<script>alert(2)</script>" not in result.content
    assert "&lt;script&gt;" in result.content


# ---------------------------------------------------------------------------
# MCP tool (optional extra)
# ---------------------------------------------------------------------------


def test_mcp_convert_tool():
    pytest.importorskip("mcp")
    import asyncio
    import importlib

    module = importlib.import_module("toa.__mcp__")
    result = asyncio.run(module.convert_to_html("# Via MCP"))
    assert "<h1>Via MCP</h1>" in result
