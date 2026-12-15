from __future__ import annotations

import logging
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO

try:
    from selectolax.lexbor import LexborHTMLParser

    _selectolax_available = True
except ImportError:
    _selectolax_available = False

logger = logging.getLogger(__name__)


class NCXParser:
    """Intelligent NCX parser"""

    @staticmethod
    def parse(content):
        """Automatically detect and parse the format."""
        try:
            return NCXParser._parse_xml(content)
        except ET.ParseError:
            pass

        ncx_xml = NCXParser._extract_ncx(content)
        if ncx_xml:
            try:
                return NCXParser._parse_xml(ncx_xml)
            except ET.ParseError:
                pass

        return NCXParser._parse_regex(content)

    @staticmethod
    def _parse_xml(xml_content):
        try:
            root = ET.fromstring(xml_content)
        except Exception as e:
            logger.debug("parse_xml error: %s", e)
            return []

        toc: list[dict[str, Any]] = []
        ns = {"ncx": "http://www.daisy.org/z3986/2005/ncx/"}
        navpoints = root.findall(".//ncx:navPoint", ns)

        if not navpoints:
            navpoints = root.findall(".//navPoint")

        for navpoint in navpoints:
            label = navpoint.find(".//ncx:navLabel/ncx:text", ns)
            if label is None:
                label = navpoint.find(".//navLabel/text")
            if label is None:
                label = navpoint.find(".//text")

            content = navpoint.find(".//ncx:content", ns)
            if content is None:
                content = navpoint.find(".//content")

            if label is not None and content is not None:
                title = label.text.strip() if label.text else ""
                src = content.get("src", "")
                if title and src:
                    toc.append({"title": title, "src": src})

        return toc

    @staticmethod
    def _extract_ncx(content):
        try:
            tree = LexborHTMLParser(content)
            body = tree.css_first("body")
            if body:
                inner = body.inner_html
                match = re.search(
                    r"(<ncx[^>]*>.*?</ncx>)", inner, re.DOTALL | re.IGNORECASE
                )
                if match:
                    return match.group(1)
        except ET.ParseError:
            pass

        match = re.search(r"(<ncx[^>]*>.*?</ncx>)", content, re.DOTALL | re.IGNORECASE)
        return match.group(1) if match else None

    @staticmethod
    def _parse_regex(content):
        toc = []
        pattern = re.compile(
            r'<navpoint[^>]*>.*?<text>(.*?)</text>.*?<content\s+src="([^"]+)"',
            re.DOTALL | re.IGNORECASE,
        )
        for match in pattern.finditer(content):
            toc.append({"title": match.group(1).strip(), "src": match.group(2).strip()})
        return toc


class EpubToSingleHtmlConverter:
    """EPUB convert to single HTML"""

    def __init__(
        self,
        epub_input: str | os.PathLike | BytesIO | BinaryIO,
        handle_asset: Callable[[bytes, str], str] | None = None,
        # output_assets_dir: str | Path | None,
    ):
        self.epub_input = epub_input
        # self.output_assets_dir = Path(output_assets_dir) if output_assets_dir else None
        self.resource_map: dict[str, str] = {}  # Resource path mapping
        self.opf_dir = ""
        self.metadata: dict[str, Any] = {}  # Book metadata
        self.toc: list[dict[str, Any]] = []  # table of contents

        # Process static resource files other than HTML and return the processed resource address. Parameters are file data, filename.
        self.handle_asset: Callable[[bytes, str], str] | None = handle_asset

    @classmethod
    def is_available(cls) -> bool:
        return _selectolax_available

    def to_html(self) -> str:
        """convert to html content"""
        with zipfile.ZipFile(self.epub_input, "r") as epub:
            # Find and parse OPF
            opf_path = self._get_opf_path(epub)
            self.opf_dir = str(Path(opf_path).parent)

            # metadata
            self._extract_metadata(epub, opf_path)

            # table of contents
            self._extract_toc(epub, opf_path)

            # ?? Extract resource files (images, CSS, etc.)
            # if self.output_assets_dir:
            self._extract_resources(epub)

            # Get reading order
            spine_order = self._get_spine_order(epub, opf_path)

            # Merge all chapters
            combined_html = self._merge_chapters(epub, spine_order)

            # Generate a complete HTML document
            final_html = self._build_complete_html(combined_html)

            return final_html

    def _get_opf_path(self, epub):
        """Get the OPF file path"""
        container = epub.read("META-INF/container.xml").decode("utf-8")
        root = ET.fromstring(container)
        ns = {"ns": "urn:oasis:names:tc:opendocument:xmlns:container"}
        return root.find(".//ns:rootfile", ns).get("full-path")

    def _extract_metadata(self, epub, opf_path):
        """Extract book metadata"""
        opf_content = epub.read(opf_path).decode("utf-8")
        root = ET.fromstring(opf_content)
        dc_ns = {"dc": "http://purl.org/dc/elements/1.1/"}

        title = root.find(".//dc:title", dc_ns)
        if title is not None and title.text:
            self.metadata["title"] = title.text

        creator = root.find(".//dc:creator", dc_ns)
        if creator is not None and creator.text:
            self.metadata["author"] = creator.text

        language = root.find(".//dc:language", dc_ns)
        if language is not None and language.text:
            self.metadata["language"] = language.text

    def _extract_toc(self, epub, opf_path) -> None:
        """Extract table of contents"""
        opf_content = epub.read(opf_path).decode("utf-8")
        root = ET.fromstring(opf_content)

        if root is None:
            return

        ns = {"ns": "http://www.idpf.org/2007/opf"}

        # Find NCX files
        for item in root.findall(".//ns:manifest/ns:item", ns):
            media_type = item.get("media-type", "")
            if "dtbncx" in media_type or item.get("id") == "ncx":
                ncx_href = item.get("href")

                if ncx_href is None:
                    break

                ncx_path = str(Path(self.opf_dir) / ncx_href)
                ncx_content = epub.read(ncx_path).decode("utf-8", errors="ignore")
                self.toc = NCXParser.parse(ncx_content)
                break

    def _get_spine_order(self, epub, opf_path) -> list[str]:
        """Get the chapter reading order"""
        opf_content = epub.read(opf_path).decode("utf-8")
        root = ET.fromstring(opf_content)
        ns = {"ns": "http://www.idpf.org/2007/opf"}

        # Build manifest mapping
        manifest = {}
        for item in root.findall(".//ns:manifest/ns:item", ns):
            manifest[item.get("id")] = item.get("href")

        # Get spine order
        order: list[str] = []
        for item in root.findall(".//ns:spine/ns:itemref", ns):
            idref = item.get("idref")
            if idref in manifest:
                href = manifest[idref]

                if href is None:
                    continue

                full_path = str(Path(self.opf_dir) / href)
                order.append(full_path)

        # print(f"chapter: {len(order)}")
        return order

    def _extract_resources(self, epub) -> None:
        """
        Extract resource files (images, CSS, fonts, etc.)
        """
        resource_extensions = (
            ".jpg",
            ".jpeg",
            ".png",
            ".gif",
            ".svg",
            ".css",
            ".ttf",
            ".otf",
            ".woff",
            ".woff2",
        )

        # if self.output_assets_dir is None:
        #     return

        # # Create resource directory
        # resource_dir = self.output_assets_dir.parent / f"{self.output_assets_dir.stem}_files"
        # resource_dir.mkdir(exist_ok=True)

        for name in epub.namelist():
            # Skip to table of contents and chapter files
            if name.endswith("/") or name.endswith(
                (".xhtml", ".html", ".htm", ".opf", ".ncx")
            ):
                continue

            if name.lower().endswith(resource_extensions):
                # read and save
                data = epub.read(name)

                # Keep original file name
                filename = Path(name).name
                # target_path = resource_dir / filename
                #
                # # The default path is the local path.
                # resource_url = f"{self.output_assets_dir.stem}_files/{filename}"
                resource_url = ""
                if callable(self.handle_asset):
                    # Pass in the necessary information such as file data, file name, and original path.
                    asset_url = self.handle_asset(data, filename)
                    if asset_url:
                        resource_url = asset_url
                        # If `handle_asset` has already processed the file upload, there is no need to save the local file.

                # target_path.write_bytes(data)

                # Record mapping: original path -> relative path
                self.resource_map[name] = resource_url
                # Also records filename mappings
                self.resource_map[filename] = resource_url

    def _merge_chapters(self, epub, spine_order) -> str:
        """Merge all chapter contents"""
        combined_body_parts = []

        for idx, href in enumerate(spine_order):
            try:
                html_content = epub.read(href).decode("utf-8", errors="ignore")

                # Extract body content
                body_content = self._extract_body_content(html_content)

                # Correct resource path
                body_content = self._fix_resource_paths(body_content, href)

                # Add a chapter title (if none exists).
                body_content = self._add_section_marker(
                    body_content, idx, Path(href).stem
                )

                combined_body_parts.append(body_content)

            except Exception:
                combined_body_parts.append(
                    f'<div class="error">Chapter {idx + 1} parsing failed</div>'
                )

        return "\n".join(combined_body_parts)

    def _extract_body_content(self, html_content) -> str:
        """Extract content from body"""
        match = re.search(
            r"<body[^>]*>(.*?)</body>", html_content, re.DOTALL | re.IGNORECASE
        )
        if match:
            return match.group(1).strip()
        return html_content

    def _fix_resource_paths(self, content, original_path) -> str:
        """Correct resource path"""
        current_dir = str(Path(original_path).parent)

        def convert(path):
            if not path:
                return path
            if path.startswith(("http://", "https://", "#", "mailto:", "data:")):
                return path

            # Build full path
            if path.startswith("/"):
                full = path.lstrip("/")
            else:
                full = str(Path(current_dir) / path)

            full = full.replace("\\", "/")

            # find resource mapping
            if full in self.resource_map:
                return self.resource_map[full]
            # if Path(full).name in self.resource_map:
            #     return self.resource_map[Path(full).name]

            return path

        # replace image src
        content = re.sub(
            r'src="([^"]*)"', lambda m: f'src="{convert(m.group(1))}"', content
        )

        # Replace the href (internal link to anchor)
        def fix_href(m):
            href = m.group(1)
            if href.endswith((".html", ".xhtml", ".htm")):
                filename = Path(href).stem
                return f'href="#chapter-{filename}"'
            return f'href="{href}"'

        content = re.sub(r'href="([^"]*)"', fix_href, content)

        # replace CSS url()
        content = re.sub(
            r'url\([\'"]?([^\'"\)]+)[\'"]?\)',
            lambda m: f'url("{convert(m.group(1))}")',
            content,
        )

        return content

    def _add_section_marker(self, body_content, idx, name) -> str:
        """Add markers to each chapter"""
        # Generate chapter IDs (for table of contents navigation).
        # Extract the ID from the original filename; use the index if it doesn't exist.
        section_id = f"chapter-{name}"

        section_html = f'''
        <section id="{section_id}" class="chapter">
            {body_content}
        </section>
        '''
        return section_html

    def _escape_html(self, text) -> str:
        """HTML escaping"""
        if not text:
            return text
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    def _build_complete_html(self, combined_body) -> str:
        """Building a complete HTML document"""

        complete_html = f"""
        <style>
            .container {{max-width: 900px;margin: 0 auto;background: white;box-shadow: 0 0 20px rgba(0,0,0,0.1);}}
            .hero {{background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);color: white;padding: 60px 40px;text-align: center;}}
            .chapter {{padding: 40px;border-bottom: 1px solid #e9ecef;}}
            .chapter-header {{margin-bottom: 30px;padding-bottom: 15px;border-bottom: 2px solid #667eea;}}
            .chapter-content {{font-size: 1.05em;}}
            .chapter-content img {{max-width: 100%;height: auto;display: block;margin: 20px auto;}}
            .footnote {{font-size: 0.9em;color: #6c757d;border-left: 3px solid #667eea;padding-left: 15px;margin: 15px 0;}}
            @media (max-width: 768px) {{.hero h1 {{ font-size: 1.8em; }} .chapter {{ padding: 25px; }} .toc-list {{ grid-template-columns: 1fr; }}}}
            .back-to-top {{position: fixed;bottom: 30px;right: 30px;background: #667eea;color: white;width: 50px;height: 50px;border-radius: 50%;display: flex;align-items: center;justify-content: center;text-decoration: none;opacity: 0;transition: opacity 0.3s;box-shadow: 0 2px 10px rgba(0,0,0,0.2);}}
            .back-to-top.visible {{opacity: 1;}}
            .back-to-top:hover {{background: #5a67d8;}}
        </style>
        <div class="container">
            <div class="hero">
                <h1>{self._escape_html(self.metadata.get("title", "EPUB book"))}</h1>
                <p>{self._escape_html(self.metadata.get("author", ""))}</p>
            </div>

            <div class="content">
                {combined_body}
            </div>
        </div>

        <a href="#" class="back-to-top" id="backToTop">↑</a>

        <script>
            const backToTop = document.getElementById('backToTop');
            window.addEventListener('scroll', () => {{
                if (window.scrollY > 300) {{
                    backToTop.classList.add('visible');
                }} else {{
                    backToTop.classList.remove('visible');
                }}
            }});

            document.querySelectorAll('a[href^="#"]').forEach(anchor => {{
                anchor.addEventListener('click', function (e) {{
                    e.preventDefault();
                    const target = document.querySelector(this.getAttribute('href'));
                    if (target) {{
                        target.scrollIntoView({{ behavior: 'smooth' }});
                    }}
                }});
            }});
        </script>"""
        return complete_html
