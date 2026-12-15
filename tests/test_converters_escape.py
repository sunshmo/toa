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


# ---------------------------------------------------------------------------
# Streaming paths (no whole-file buffering where avoidable)
# ---------------------------------------------------------------------------


class _NonSeekableStream(io.RawIOBase):
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def seekable(self) -> bool:
        return False


def test_jsonl_streaming_many_rows(toa):
    lines = [b'{"a": %d}' % i for i in range(2000)]
    lines.append(b'{"a": 2000, "z_last": "<script>bad</script>"}')
    result = toa.convert(io.BytesIO(b"\n".join(lines)), InputInfo(extension=".jsonl"))
    assert "<th>z_last</th>" in result.content
    assert "<td>1999</td>" in result.content
    assert "<script>bad</script>" not in result.content


def test_json_non_seekable_direct_converter():
    from toa.converters._json import JsonConverter

    result = JsonConverter().convert(
        _NonSeekableStream(b'{"k": "<v>"}'), InputInfo(extension=".json")
    )
    assert "&lt;v&gt;" in result.content


def test_xml_non_seekable_direct_converter():
    from toa.converters._xml import XmlConverter

    result = XmlConverter().convert(
        _NonSeekableStream(b"<root><a>text</a></root>"),
        InputInfo(extension=".xml"),
    )
    assert 'class="xml-root"' in result.content
    assert "text" in result.content


def _minimal_pdf(text: str = "HelloStreaming") -> bytes:
    content = f"BT /F1 24 Tf 100 700 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode()
    return bytes(out)


def test_pdf_parse_from_seekable_stream_restores_position(toa, tmp_path):
    pytest.importorskip("pdfplumber")
    from toa.engines import PDFParser

    if not PDFParser.is_available():
        pytest.skip("pdfplumber not available")

    data = _minimal_pdf()

    stream = io.BytesIO(data)
    html = PDFParser.parse(stream)
    assert stream.tell() == 0
    assert "HelloStreaming" in html

    # Real file objects (BufferedReader) take the same direct path.
    target = tmp_path / "sample.pdf"
    target.write_bytes(data)
    result = toa.convert(str(target))
    assert "HelloStreaming" in result.content


def test_epub_minimal_book(toa):
    pytest.importorskip("selectolax")
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        z.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="BookID" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>Sample Book</dc:title><dc:creator>Tester</dc:creator>"
            "<dc:language>en</dc:language></metadata>"
            "<manifest>"
            '<item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
            "</manifest>"
            '<spine toc="ncx"><itemref idref="ch1"/></spine></package>',
        )
        z.writestr(
            "OEBPS/toc.ncx",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<ncx xmlns="http://www.daisy.org/z3986/2003/ncx" version="2005-1"><head></head>'
            "<docTitle><text>Sample Book</text></docTitle>"
            '<navMap><navPoint id="n1" playOrder="1">'
            "<navLabel><text>Chapter 1</text></navLabel>"
            '<content src="chapter1.xhtml"/></navPoint></navMap></ncx>',
        )
        z.writestr(
            "OEBPS/chapter1.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter 1</title></head>'
            "<body><h1>Chapter One</h1><p>epub body text</p></body></html>",
        )
    buf.seek(0)

    result = toa.convert(buf, InputInfo(extension=".epub"))
    assert "Sample Book" in result.content
    assert "Chapter One" in result.content
    assert "epub body text" in result.content


def test_pptx_text_and_table_escaped(toa):
    pptx_module = pytest.importorskip("pptx")
    prs = pptx_module.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank layout
    textbox = slide.shapes.add_textbox(100, 100, 3000, 1000)
    textbox.text_frame.text = "Slide <script>alert(1)</script> text"
    table_shape = slide.shapes.add_table(2, 2, 100, 3000, 3000, 1000)
    table_shape.table.cell(0, 0).text = "<b>cell</b>"
    table_shape.table.cell(1, 1).text = "plain"

    buf = io.BytesIO()
    prs.save(buf)
    buf.seek(0)

    result = toa.convert(buf, InputInfo(extension=".pptx"))
    assert "Slide" in result.content
    assert "<script>alert(1)</script>" not in result.content
    assert "&lt;script&gt;" in result.content
    assert "<b>cell</b>" not in result.content


def test_xls_fixture_escapes_and_formats_numbers(toa):
    # tests/fixtures/sample.xls was generated once with xlwt (sheet
    # "Data <Sheet>", header + script cell + 42.0 + blank row + 3.5)
    # and committed so CI needs only xlrd (the [excel] extra) to read it.
    from pathlib import Path

    from toa.converters._xls import XlsConverter

    if not XlsConverter().check_dependencies:
        pytest.skip("xlrd not available")

    fixture = Path(__file__).parent / "fixtures" / "sample.xls"
    result = toa.convert(str(fixture))

    assert "Data &lt;Sheet&gt;" in result.content
    assert "&lt;b&gt;Name&lt;/b&gt;" in result.content
    assert "<script>alert(1)</script>" not in result.content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in result.content
    # Integral floats render without the trailing .0; fractions keep theirs.
    assert "<td>42</td>" in result.content
    assert "42.0" not in result.content
    assert "<td>3.5</td>" in result.content
