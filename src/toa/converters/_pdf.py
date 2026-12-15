from __future__ import annotations

import logging
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..engines import PDFParser
from ..utils import InputInfo, OutputInfo

logger = logging.getLogger(__name__)


class PdfConverter(BaseConverter):
    """Convert pdf content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return PDFParser.is_available()

    @property
    def mime_types(self) -> list[str]:
        return ["application/pdf"]

    @property
    def suffixes(self) -> list[str]:
        return [".pdf"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        engine = output_info.engine if output_info else "default"

        try:
            content = ""

            if engine == "default":
                """Rendering PDF data using canvas"""
                content = PDFParser.parse(input_stream)
            elif engine == "iframe":
                content = PdfConverter._iframe_template(
                    output_info.source_url if output_info else None
                )
            elif engine == "pdf_dist":
                content = PdfConverter._pdf_dist_template(
                    output_info.source_url if output_info else None
                )
            else:
                logger.warning("Unknown engine: %s", engine)

            return ConversionResult(content=content)

        except Exception as e:
            raise e

    @classmethod
    def _iframe_template(cls, src: str | None) -> str:
        return f"""<iframe id="pdf-iframe" width="100%" height="800" src="{str(src)}" frameborder="0"></iframe>"""

    @classmethod
    def _pdf_dist_template(cls, src: str | None) -> str:
        return f"""<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/pdfjs-dist@6.0.227/web/pdf_viewer.css">
    <style>#pdf-viewer-root{{padding:10px}}
        .pdf-page-container {{position: relative;margin-bottom: 20px;background-color: #e9e9e9;box-shadow: 0 4px 10px rgba(0,0,0,0.2);width: 750px;height: 1060px;display: flex;justify-content: center;align-items: center;}}
        .loading-tip {{color: #666;font-family: sans-serif;font-size: 16px;}}
        canvas {{position: absolute;top: 0;left: 0;display: block;}}
    </style><div id="pdf-viewer-root"></div><script type="module">
        import * as pdfjsLib from 'https://cdn.jsdelivr.net/npm/pdfjs-dist@6.0.227/build/pdf.min.mjs';
        pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdn.jsdelivr.net/npm/pdfjs-dist@6.0.227/build/pdf.worker.min.mjs';

        const scale = 1.5;
        const CMAP_URL = 'https://cdn.jsdelivr.net/npm/pdfjs-dist@6.0.227/cmaps/';
        let pdfDoc = null;

        // parse location parameter
        const url = "{str(src) if src else ""}" || new URLSearchParams(window.location.search).get('url');

        url && pdfjsLib.getDocument({{
            url: decodeURIComponent(url),
            cMapUrl: CMAP_URL,
            cMapPacked: true
        }}).promise.then(pdf => {{
            pdfDoc = pdf;
            const containerRoot = document.getElementById('pdf-viewer-root');

            console.log(`load pdf success，total ${{pdf.numPages}} pages`);

            for (let i = 1; i <= pdf.numPages; i++) {{
                const pageDiv = document.createElement('div');
                pageDiv.className = 'pdf-page-container';
                pageDiv.setAttribute('data-page-num', i);
                pageDiv.innerHTML = `<div class="loading-tip">loading...</div>`;
                containerRoot.appendChild(pageDiv);
            }}

            startLazyLoading();
        }}).catch(err => {{
            console.error('PDF load failed:', err);
        }});

        function startLazyLoading() {{
            const options = {{
                root: null,
                rootMargin: '200px 0px',
                threshold: 0.01
            }};

            const observer = new IntersectionObserver((entries, observer) => {{
                entries.forEach(entry => {{
                    if (entry.isIntersecting) {{
                        const targetDiv = entry.target;
                        const pageNum = parseInt(targetDiv.getAttribute('data-page-num'));

                        if (!targetDiv.classList.contains('rendered')) {{
                            targetDiv.classList.add('rendered');
                            renderPage(pageNum, targetDiv);
                        }}
                        observer.unobserve(targetDiv);
                    }}
                }});
            }}, options);

            const allPages = document.querySelectorAll('.pdf-page-container');
            allPages.forEach(page => observer.observe(page));
        }}

        function renderPage(pageNum, container) {{
            pdfDoc.getPage(pageNum).then(page => {{
                const viewport = page.getViewport({{ scale: scale }});

                container.style.width = viewport.width + 'px';
                container.style.height = viewport.height + 'px';
                container.innerHTML = '';

                // create Canvas
                const canvas = document.createElement('canvas');
                const context = canvas.getContext('2d');
                canvas.width = viewport.width;
                canvas.height = viewport.height;
                container.appendChild(canvas);

                // create Text Layer
                const textLayerDiv = document.createElement('div');
                textLayerDiv.className = 'textLayer';
                textLayerDiv.style.width = viewport.width + 'px';
                textLayerDiv.style.height = viewport.height + 'px';

                textLayerDiv.style.setProperty('--scale-factor', viewport.scale);
                container.appendChild(textLayerDiv);

                // render
                const renderContext = {{ canvasContext: context, viewport: viewport }};
                return page.render(renderContext).promise.then(() => {{
                    return {{ page, viewport, textLayerDiv }};
                }});
            }}).then(({{ page, viewport, textLayerDiv }}) => {{
                // render text
                return page.getTextContent().then(textContent => {{
                    const textLayer = new pdfjsLib.TextLayer({{
                        textContentSource: textContent,
                        container: textLayerDiv,
                        viewport: viewport
                    }});
                    return textLayer.render();
                }});
            }}).then(() => {{
                console.log(`render success`);
            }}).catch(err => {{
                console.error(`render error:`, err);
            }});
        }}
    </script>"""
