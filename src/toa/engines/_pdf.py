import base64
import io
from typing import Any, BinaryIO, cast

try:
    import pdfplumber

    _pdfplumber_available = True
except ImportError:
    _pdfplumber_available = False


class PDFParser:
    @classmethod
    def is_available(cls) -> bool:
        return _pdfplumber_available

    @classmethod
    def parse(cls, input_stream: BinaryIO) -> str:
        pdf_pages = []
        # pdfplumber/pdfminer can read a seekable stream directly;
        # avoid copying the whole file into a second BytesIO then.
        # Non-seekable streams fall back to a buffered copy.
        position: int | None = None
        seekable = False
        try:
            position = input_stream.tell()
            seekable = input_stream.seekable()
        except Exception:
            position = None
            seekable = False

        source: BinaryIO = (
            input_stream if seekable else io.BytesIO(input_stream.read())
        )
        try:
            with pdfplumber.open(cast(Any, source)) as pdf:
                for page_num, page in enumerate(pdf.pages):
                    pdf_pages.append(cls._pdfplumber_parse_data(page, page_num))
        finally:
            if seekable and position is not None:
                try:
                    input_stream.seek(position)
                except Exception:
                    pass

        return cls._build_pdfplumber_html(pdf_pages)

    @classmethod
    def get_word(cls, current_word) -> dict[str, Any]:
        from collections import Counter

        word = "".join(w["text"] for w in current_word)

        # Count the frequency of each attribute
        x_counter = Counter(ch["x"] for ch in current_word)
        size_counter = Counter(ch["size"] for ch in current_word)
        color_counter = Counter(ch["color"] for ch in current_word)
        font_counter = Counter(ch["font"] for ch in current_word)
        bold_counter = Counter(ch["bold"] for ch in current_word)
        italic_counter = Counter(ch["italic"] for ch in current_word)
        opacity_counter = Counter(ch["opacity"] for ch in current_word)

        # Take the value that appears most frequently.（most_common(1)[0][0]）
        most_common_x = x_counter.most_common(1)[0][0]
        most_common_size = size_counter.most_common(1)[0][0]
        most_common_color = color_counter.most_common(1)[0][0]
        most_common_font = font_counter.most_common(1)[0][0]
        most_common_bold = bold_counter.most_common(1)[0][0]
        most_common_italic = italic_counter.most_common(1)[0][0]
        most_common_opacity = opacity_counter.most_common(1)[0][0]

        return {
            "text": word,
            "x": most_common_x,
            "y": current_word[0][
                "y"
            ],  # y is still based on the first character (or frequency statistics).
            "width": sum(ch["width"] for ch in current_word),
            "height": most_common_size,  # Or use the height with the highest frequency ???
            "size": most_common_size,
            "color": most_common_color,
            "font": most_common_font,
            "bold": most_common_bold,
            "italic": most_common_italic,
            "opacity": most_common_opacity,
        }

    @classmethod
    def words_from_chars(cls, chars, **kwargs) -> list[dict[str, Any]]:
        """
        Args:
            chars: list of chars
            **kwargs: Dynamically calculate the horizontal and vertical spacing between characters
                - x_threshold: horizontal spacing
                - y_threshold: vertical spacing
        """
        words: list[dict[str, Any]] = []
        current_word: list[dict[str, Any]] = []

        x_threshold = kwargs.get("x_threshold")
        y_threshold = kwargs.get("y_threshold")

        x_threshold_fn = kwargs.get("x_threshold_fn")
        y_threshold_fn = kwargs.get("y_threshold_fn")

        for _i, char in enumerate(chars):
            if char.get("width") < 1:
                pass
            if not current_word:
                current_word.append(char)
                continue

            prev = current_word[-1]
            x_gap = char["x"] - (prev["x"] + prev["width"])

            # dynamic threshold
            if callable(x_threshold_fn) and x_threshold is None:
                x_threshold = x_threshold_fn(prev, char)
            else:
                avg_width = (prev["width"] + char["width"]) / 2
                x_threshold = x_threshold or avg_width * 0.1  # 0.3 ~ 0.5 ??

            if callable(y_threshold_fn) and y_threshold is None:
                y_threshold = y_threshold_fn(prev, char)
            else:
                avg_height = (prev["height"] + char["height"]) / 2
                y_threshold = y_threshold or avg_height * 0.2  # 0.3 ~ 0.5 ??

            if x_gap > x_threshold:
                # as new words
                words.append(cls.get_word(current_word))
                current_word = [char]
            else:
                if abs(char["y"] - prev["y"]) <= y_threshold:
                    current_word.append(char)
                else:
                    # as new words
                    words.append(cls.get_word(current_word))
                    current_word = [char]

        if current_word:
            words.append(cls.get_word(current_word))

        return words

    @classmethod
    def _pdfplumber_parse_data(cls, page, page_num: int) -> dict[str, Any]:
        page_data: dict[str, Any] = {
            "page_num": page_num,
            "width": page.width,
            "height": page.height,
            "texts": [],
            "images": [],
            "links": [],
            "vectors": [],
            "annotations": [],
            "min_width": 0,
            # char min width, The same char has different width in different font family. Each page of the PDF has a different minimum character width.
        }

        # Extract text (position and style of each character)
        for char in page.chars:
            # color
            color = char.get("non_stroking_color", (0, 0, 0))
            if isinstance(color, tuple) and len(color) >= 3:
                color_rgb = f"rgb({int(color[0] * 255)}, {int(color[1] * 255)}, {int(color[2] * 255)})"
            else:
                color_rgb = "black"

            # font style
            font_name = char.get("fontname", "sans-serif")
            is_bold = "bold" in font_name.lower() or "black" in font_name.lower()
            is_italic = "italic" in font_name.lower() or "oblique" in font_name.lower()

            page_data["texts"].append(
                {  # type: ignore
                    "text": char["text"],
                    "x": char["x0"],
                    "y": char["top"],
                    "width": char["width"],
                    "height": char["height"],
                    "size": char.get("size", 12),
                    "color": color_rgb,
                    "font": font_name,
                    "bold": is_bold,
                    "italic": is_italic,
                    "opacity": char.get("non_stroking_opacity", 1.0),
                }
            )

        # Extract image
        for img in page.images:
            if "stream" in img:
                img_data = img["stream"].get_data()
                page_data["images"].append(
                    {  # type: ignore
                        "x": img["x0"],
                        "y": img["top"],
                        "width": img["width"],
                        "height": img["height"],
                        "data": base64.b64encode(img_data).decode(),
                        "mime": img.get("imagemode", "RGB"),
                    }
                )

        # Extract links
        if hasattr(page, "annots") and page.annots:
            for annot in page.annots:
                if annot.get("uri"):
                    page_data["links"].append(
                        {  # type: ignore
                            "url": annot["uri"],
                            "x": annot["x0"],
                            "y": annot["top"],
                            "width": annot["width"],
                            "height": annot["height"],
                        }
                    )

        # Extract vector graphics (lines)
        for line in page.lines:
            page_data["vectors"].append(
                {  # type: ignore
                    "type": "line",
                    "x0": line["x0"],
                    "y0": line["top"],
                    "x1": line["x1"],
                    "y1": line["bottom"],
                    "width": line.get("width", 1),
                    "color": "black",
                }
            )

        # Extract rectangle
        for rect in page.rects:
            page_data["vectors"].append(
                {  # type: ignore
                    "type": "rect",
                    "x": rect["x0"],
                    "y": rect["top"],
                    "width": rect["width"],
                    "height": rect["height"],
                    "fill": rect.get("fill", False),
                    "color": "gray",
                }
            )

        # Extracting curves (Bezier curves)
        if hasattr(page, "curves"):
            for curve in page.curves:
                page_data["vectors"].append(
                    {  # type: ignore
                        "type": "curve",
                        "points": curve.get("points", []),
                        "color": "black",
                    }
                )

        # Extract highlighted annotations
        if hasattr(page, "annots") and page.annots:
            for annot in page.annots:
                if annot.get("subtype") == "Highlight":
                    page_data["annotations"].append(
                        {  # type: ignore
                            "type": "highlight",
                            "x": annot["x0"],
                            "y": annot["top"],
                            "width": annot["width"],
                            "height": annot["height"],
                            "color": annot.get("color", (1, 1, 0)),
                        }
                    )

        words = cls.words_from_chars(page_data["texts"])

        page_data["words"] = words

        return page_data

    @classmethod
    def _build_pdfplumber_html(cls, pdf_pages: list[dict]) -> str:
        import json

        html_parts = [
            """<style>
                .container {max-width: 1200px;margin: 0 auto;position: relative;}
                .page-container {position: relative;margin: 20px auto;box-shadow: 0 0 20px rgba(0,0,0,0.2);background: white;}
                canvas {display: block;width: 100%;height: auto;cursor: default;}
                .text-layer {position: absolute;top: 0;left: 0;right: 0;bottom: 0;z-index: 10;background: transparent;color: transparent;user-select: text;-webkit-user-select: text;pointer-events: auto;}
                .link-layer {
                    position: absolute;top: 0;left: 0;pointer-events: auto;
                    a {
                        position: absolute;cursor: pointer;background: rgba(0,0,255,0.1);border: 1px solid rgba(0,0,255,0.3);display: block;
                        &:hover {background: rgba(0,0,255,0.3);}
                    }
                }
                .toolbar {position: fixed;bottom: 20px;right: 20px;background: white;border-radius: 5px;padding: 10px;box-shadow: 0 0 10px rgba(0,0,0,0.2);z-index: 1000;}
                .sidebar {
                    position: fixed;left: 20px;top: 20px;width: 250px;background: white;border-radius: 5px;padding: 15px;box-shadow: 0 0 10px rgba(0,0,0,0.2);max-height: 80vh;overflow-y: auto;z-index: 1000;
                    a {cursor: pointer;color: #0066cc;text-decoration: none;}
                }
                @media print {.sidebar, .toolbar { display: none; }}
            </style>""",
            '<div class="container">',
            '<div class="sidebar">',
            "<h4>📑 Page Navigator</h4>",
            "<ul>",
        ]

        # bookmark
        for page in pdf_pages:
            html_parts.append(
                f'<li><a onclick="scrollToPage({page["page_num"]})">Page {page["page_num"] + 1} / {len(pdf_pages)}</a></li>'
            )
        html_parts.append("</ul></div>")

        # toolbar
        html_parts.append('<div class="toolbar">')
        html_parts.append('<button onclick="zoomIn()">🔍 +</button>')
        html_parts.append('<button onclick="zoomOut()">🔍 -</button>')
        html_parts.append('<button onclick="resetZoom()">Reset</button>')
        html_parts.append(
            '<button onclick="copySelectedText()">📋 Copy selected text</button>'
        )
        html_parts.append("</div>")

        # pdf data
        html_parts.append(
            f"<script>const pagesData = {json.dumps(pdf_pages, ensure_ascii=False)};</script>"
        )

        # create Canvas for each pdf（Use the data- attribute to store the original size.）
        #
        # Create a Canvas + transparent text layer
        # A transparent text layer is used for copying.
        for _idx, page in enumerate(pdf_pages):
            page_id = f"page_{page['page_num']}"

            html_parts.append(f'''
                    <div class="page-container" id="container_{page_id}"
                         style="width:{page["width"]}px;"
                         data-original-width="{page["width"]}"
                         data-original-height="{page["height"]}">
                        <canvas id="{page_id}" data-width="{page["width"]}"
                                data-height="{page["height"]}">
                        </canvas>
                        <svg class="text-layer" id="text_layer_{page_id}"
                             style="width:{page["width"]}px; height:{page["height"]}px;">
                        </canvas>
                        <div class="link-layer" id="links_{page_id}"
                             style="width:{page["width"]}px; height:{page["height"]}px;">
                        </div>
                    </div>
                    ''')
        html_parts.append("</div>")
        html_parts.append("""
            <script>
            // canvas context setting, Need to obtain device resolution
            let currentScale = 1.0;
            const devicePixelRatio = window.devicePixelRatio || 1;

            // Initialize all Canvas sizes (supports high-definition screens)
            function initCanvasSizes() {
                document.querySelectorAll('.page-container canvas').forEach(canvas => {
                    const container = canvas.closest('.page-container');
                    const originalWidth = parseFloat(container.dataset.originalWidth);
                    const originalHeight = parseFloat(container.dataset.originalHeight);

                    // Set the actual pixels of the Canvas to: original size × device pixel ratio.
                    canvas.width = originalWidth * devicePixelRatio;
                    canvas.height = originalHeight * devicePixelRatio;

                    // Set the CSS display size to the original size.
                    canvas.style.width = `${originalWidth}px`;
                    canvas.style.height = `${originalHeight}px`;

                    // Save the scaling factor for plotting purposes.
                    canvas.scaleFactor = devicePixelRatio;
                });
            }

            // Render all pages
            function renderAllPages() {
                initCanvasSizes();
                pagesData.forEach(pageData => {
                    renderCanvas(pageData);
                    renderTextLayer(pageData);  // ensure the texts could be selected
                    renderLinks(pageData);
                });
            }

            // render Canvas (High-definition)
            function renderCanvas(pageData) {
                const canvas = document.getElementById(`page_${pageData.page_num}`);
                if (!canvas) return;

                const ctx = canvas.getContext('2d');
                const scale = canvas.scaleFactor || 1;
                const width = canvas.width / scale;   // logical width
                const height = canvas.height / scale; // logical height

                // Scaling context to make the coordinate system uniform
                ctx.setTransform(scale, 0, 0, scale, 0, 0);

                ctx.clearRect(0, 0, width, height);
                ctx.fillStyle = 'white';
                ctx.fillRect(0, 0, width, height);

                // Adjust the text rendering quality to ensure the text is not blurry.
                ctx.textRendering = 'geometricPrecision';
                ctx.imageSmoothingEnabled = true;
                ctx.imageSmoothingQuality = 'high';

                pageData.images.forEach(img => {
                    const image = new Image();
                    image.onload = () => {
                        ctx.drawImage(image, img.x, img.y, img.width, img.height);
                    };
                    image.src = `data:image/png;base64,${img.data}`;
                });

                // Draw vector graphics
                pageData.vectors.forEach(vec => {
                    ctx.save();

                    if (vec.type === 'line') {
                        ctx.beginPath();
                        ctx.moveTo(vec.x0, vec.y0);
                        ctx.lineTo(vec.x1, vec.y1);
                        ctx.strokeStyle = vec.color;
                        ctx.lineWidth = vec.width || 1;
                        ctx.stroke();
                    }
                    else if (vec.type === 'rect') {
                        if (vec.fill) {
                            ctx.fillStyle = vec.color;
                            ctx.fillRect(vec.x, vec.y, vec.width, vec.height);
                        } else {
                            ctx.strokeStyle = vec.color;
                            ctx.strokeRect(vec.x, vec.y, vec.width, vec.height);
                        }
                    }
                    else if (vec.type === 'curve') {
                        if (vec.points && vec.points.length >= 3) {
                            ctx.beginPath();
                            ctx.moveTo(vec.points[0][0], vec.points[0][1]);
                            for (let i = 1; i < vec.points.length; i += 3) {
                                ctx.bezierCurveTo(
                                    vec.points[i][0], vec.points[i][1],
                                    vec.points[i+1][0], vec.points[i+1][1],
                                    vec.points[i+2][0], vec.points[i+2][1]
                                );
                            }
                            ctx.stroke();
                        }
                    }

                    ctx.restore();
                });

                // Draw highlighted annotations
                pageData.annotations.forEach(ann => {
                    if (ann.type === 'highlight') {
                        ctx.fillStyle = `rgba(255, 255, 0, 0.3)`;
                        ctx.fillRect(ann.x, ann.y, ann.width, ann.height);
                    }
                });

                // render text
                [...pageData.texts].sort((a, b) => a.y - b.y).forEach(text => {
                    ctx.save();

                    let fontStyle = '';
                    if (text.bold) fontStyle += 'bold ';
                    if (text.italic) fontStyle += 'italic ';

                    // Font size doesn't need to be multiplied by scale; scaling by ctx is sufficient.
                    fontStyle += `${text.size}px "${text.font || 'sans-serif'}"`;
                    ctx.font = fontStyle;

                    // Anti-aliasing settings
                    ctx.textRendering = 'geometricPrecision';

                    ctx.fillStyle = text.color || '#000000';
                    ctx.globalAlpha = text.opacity || 1.0;

                    // Coordinate rounding to avoid subpixel blur
                    const x = Math.round(text.x);
                    const y = Math.round(text.y + text.size * 0.5);

                    ctx.fillText(text.text, x, y);
                    ctx.restore();
                });
            }

            // Render the link layer (requires synchronized scaling).
            function renderLinks(pageData) {
                const container = document.getElementById(`links_${pageData.page_num}`);
                if (!container) return;

                container.innerHTML = '';
                const scale = currentScale;

                pageData.links.forEach(link => {
                    const a = document.createElement('a');
                    a.href = link.url;
                    a.target = '_blank';
                    a.style.position = 'absolute';
                    a.style.left = `${link.x * scale}px`;
                    a.style.top = `${link.y * scale}px`;
                    a.style.width = `${link.width * scale}px`;
                    a.style.height = `${link.height * scale}px`;
                    a.title = link.url;
                    container.appendChild(a);
                });
            }

            // Render the text layer (transparent but selectable text).
            function renderTextLayer(pageData) {
                const textLayerDiv = document.getElementById(`text_layer_page_${pageData.page_num}`);
                if (!textLayerDiv) return;

                textLayerDiv.innerHTML = '';
                pageData.words.forEach(word => {
                    const span = document.createElementNS('http://www.w3.org/2000/svg', 'text');
                    span.textContent = word.text;

                    // Set the position (to be exactly the same as the Canvas rendering position).
                    span.setAttribute('x', word.x);
                    span.setAttribute('y', word.y);
                    span.setAttribute('dominant-baseline', 'hanging');
                    span.setAttribute('font-size', `${word.size}px`);
                    span.setAttribute('font-family', `"${word.font || 'sans-serif'}", sans-serif`);
                    span.setAttribute('font-weight', word.bold ? 'bold' : 'normal');
                    span.setAttribute('font-style', word.italic ? 'italic' : 'normal');
                    span.setAttribute('fill', 'transparent');

                    textLayerDiv.appendChild(span);
                });
            }

            // Scaling function (re-rendering)
            function zoomIn() {
                currentScale = Math.min(currentScale * 1.2, 3.0);
                applyZoom();
            }

            function zoomOut() {
                currentScale = Math.max(currentScale / 1.2, 0.5);
                applyZoom();
            }

            function resetZoom() {
                currentScale = 1.0;
                applyZoom();
            }

            function applyZoom() {
                const containers = document.querySelectorAll('.page-container');
                containers.forEach(container => {
                    const canvas = container.querySelector('canvas');
                    const linkLayer = container.querySelector('.link-layer');
                    const textLayer = container.querySelector('.text-layer');
                    const originalWidth = parseFloat(container.dataset.originalWidth);
                    const originalHeight = parseFloat(container.dataset.originalHeight);

                    // scale container
                    container.style.width = `${originalWidth * currentScale}px`;

                    // Scaling Canvas CSS Display
                    canvas.style.width = `${originalWidth * currentScale}px`;
                    canvas.style.height = `${originalHeight * currentScale}px`;

                    // Text layer scaling
                    textLayer.style.transform = `scale(${currentScale})`;
                    textLayer.style.transformOrigin = 'top left';

                    // Zoom link layer
                    linkLayer.style.transform = `scale(${currentScale})`;
                    linkLayer.style.transformOrigin = 'top left';
                });

                // Re-render the text to ensure clarity after scaling.
                pagesData.forEach(pageData => {
                    renderCanvas(pageData);
                    renderTextLayer(pageData);
                    renderLinks(pageData);
                });
            }

            class MouseTextSelector {
                constructor() {
                    this.selectedNodes = new Set();
                    this.init();
                }

                init() {
                    document.addEventListener('mouseup', (e) => {
                        this.captureSelection();
                    });
                }

                captureSelection() {
                    const selection = window.getSelection();
                    if (selection.isCollapsed) return; // no text has selected

                    this.clear();

                    // Iterate through all selected ranges
                    for (let i = 0; i < selection.rangeCount; i++) {
                        const range = selection.getRangeAt(i);
                        this.processRange(range);
                    }
                }

                processRange(range) {
                    // Get the selected nodes
                    const nodes = this.getNodesInRange(range);

                    nodes.forEach(node => {
                        // Only element nodes are recorded, and duplicates are not recorded.
                        if (node.nodeType === Node.ELEMENT_NODE && !this.selectedNodes.has(node)) {
                            this.selectedNodes.add(node);
                            node.classList.add('mouse-selected');
                        }
                    });
                }

                getNodesInRange(range) {
                    const nodes = [];
                    const startNode = range.startContainer;
                    const endNode = range.endContainer;

                    // Get all nodes from startNode to endNode
                    const walker = document.createTreeWalker(
                        range.commonAncestorContainer,
                        NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
                        {
                            acceptNode: (node) => {
                                if (range.intersectsNode(node)) {
                                    return NodeFilter.FILTER_ACCEPT;
                                }
                                return NodeFilter.FILTER_SKIP;
                            }
                        }
                    );

                    let node;
                    while (node = walker.nextNode()) {
                        if (node.nodeType === Node.TEXT_NODE && node.textContent.trim()) {
                            nodes.push(node.parentElement); // record parent element
                        } else if (node.nodeType === Node.ELEMENT_NODE) {
                            nodes.push(node);
                        }
                    }

                    return [...new Set(nodes)];
                }

                clear() {
                    this.selectedNodes.forEach(node => {
                        node.classList.remove('mouse-selected');
                    });
                    this.selectedNodes.clear();
                }

                getSelectedNodes() {
                    return Array.from(this.selectedNodes);
                }
            }

            // init mouse event
            const selector = new MouseTextSelector();

            function initSmartCopy(svgElement) {
                svgElement.addEventListener('copy', (e) => {
                    const selection = window.getSelection();
                    if (!selection.rangeCount) return;

                    const range = selection.getRangeAt(0);
                    const texts = Array.from(svgElement.querySelectorAll('text'));

                    // get selected text element
                    const selectedTexts = texts.filter(text => {
                        return selection.containsNode(text, true);
                    });

                    // Sort by visual position
                    const sorted = selectedTexts.map(text => ({
                        element: text,
                        rect: text.getBoundingClientRect()
                    })).sort((a, b) => {
                        // First order by y (a tolerance of 5px is considered as being in the same category).
                        const yDiff = a.rect.top - b.rect.top;
                        if (Math.abs(yDiff) > 5) return yDiff;
                        // same line order by x
                        return a.rect.left - b.rect.left;
                    });

                    let result = '';
                    let lastY = null;
                    sorted.forEach(({ element, rect }, index) => {
                        if (lastY !== null && Math.abs(rect.top - lastY) > 5) {
                            result += `\n`;
                        }
                        result += element.textContent + (index == sorted.length - 1 ? '' : ' ');
                        lastY = rect.top;
                    });

                    e.clipboardData.setData('text/plain', result);
                    e.preventDefault();
                });
            }

            function initSmartCopyBinding() {
                const textLayers = document.querySelectorAll('.text-layer')
                Array.prototype.forEach.call(textLayers, initSmartCopy);
            }

            // copy selected text
            function copySelectedText() {
                const selectedText = window.getSelection().toString().split(/\\s/);
                if (selectedText) {
                    navigator.clipboard.writeText(selectedText).then(() => console.log(selectedText)).catch(err => {
                        console.error('copy failed:', err);
                    });
                } else {
                    alert('Please select the text you want to copy first.');
                }
            }

            function scrollToPage(pageNum) {
                const container = document.getElementById(`container_page_${pageNum}`);
                if (container) {
                    container.scrollIntoView({ behavior: 'smooth', block: 'start' });
                }
            }

            window.addEventListener('load', () => {
                renderAllPages();
                initSmartCopyBinding();
            });
            </script>
            """)

        return "\n".join(html_parts)
