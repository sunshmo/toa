import xml.sax
from collections import defaultdict
from html import escape
from io import BytesIO


class XMLToHTMLHandler(xml.sax.ContentHandler):
    """
    General XML to HTML processor
    """

    def __init__(self, mode="table", max_depth=3, pretty=True):
        """
        Args:
            mode: conversion mode ('table', 'tree', 'auto')
            max_depth: Maximum depth (for tree view)
            pretty: Whether to format HTML
        """
        super().__init__()
        self.mode = mode
        self.max_depth = max_depth
        self.pretty = pretty

        # Status management
        self.current_path = []
        self.current_element = None
        self.characters_buffer = []

        # data structure
        self.root_elements = []
        self.element_stack = []
        self.record_count = 0

        # structural analysis
        self.structure = defaultdict(set)  # Record all possible field paths
        self.element_counts = defaultdict(int)

        # HTML result
        self.html_parts = []
        self.indent_level = 0

        # Auto detect mode
        self.auto_detect_mode = None
        self.sample_size = 100
        self._node_counter = 0

    def startElement(self, name, attrs):  # noqa: N802 - xml.sax callback name
        # Flush text collected so far into the parent element (mixed content).
        if self.element_stack and self.characters_buffer:
            self.element_stack[-1]["text"] += "".join(self.characters_buffer)
        self.characters_buffer = []

        element = {
            "name": name,
            "attributes": dict(attrs.items()) if attrs else {},
            "text": "",
            "children": [],
        }
        if self.element_stack:
            self.element_stack[-1]["children"].append(element)
        else:
            self.root_elements.append(element)
        self.element_stack.append(element)
        self.element_counts[name] += 1
        self.current_element = element
        self.current_path.append(name)

    def endElement(self, name):  # noqa: N802 - xml.sax callback name
        if self.element_stack:
            element = self.element_stack.pop()
            element["text"] = (
                element.get("text", "") + "".join(self.characters_buffer)
            ).strip()
            self.current_element = (
                self.element_stack[-1] if self.element_stack else None
            )
        self.characters_buffer = []
        if self.current_path:
            self.current_path.pop()

    def characters(self, content):
        if content.strip():
            self.characters_buffer.append(content)

    def _detect_best_mode(self):
        """Automatically detects the most suitable display mode"""
        # Check if it fits the table display.
        if len(self.root_elements) == 1:
            first_elem = self.root_elements[0]

            # If all elements under the root element are isomorphic children
            children = first_elem.get("children", [])
            if children and all(c["name"] == children[0]["name"] for c in children):
                # Check field consistency
                first_child_fields = set(self._get_all_fields(children[0]))
                for child in children[1 : min(10, len(children))]:
                    if set(self._get_all_fields(child)) != first_child_fields:
                        return "tree"
                return "table"
        return "tree"

    def _get_all_fields(self, element, prefix=""):
        """Recursively retrieve all field names"""
        fields = []
        if prefix:
            fields.append(prefix)
        else:
            fields.append(element["name"])

        for child in element.get("children", []):
            fields.extend(
                self._get_all_fields(
                    child, f"{prefix}/{child['name']}" if prefix else child["name"]
                )
            )
        return fields

    def _generate_html(self):
        """Generate HTML content"""

        # html result xml-root
        self._add_line('<div class="xml-root">')
        self._add_line(
            f"  <p>Mode: {self.auto_detect_mode} | Root elements: {len(self.root_elements)} | Total elements: {sum(self.element_counts.values())}</p>"
        )

        # Generate content based on patterns
        if self.auto_detect_mode == "table":
            self._generate_table_view()
        else:
            self._generate_tree_view()

        self._add_line("</div>")

    def _get_styles(self):
        return """
        <style>
            .xml-root {
                background-color: #e3f2fd;padding: 10px;border-radius: 5px;margin-bottom: 20px;
                .tree {font-family: monospace;background-color: white;padding: 20px;border-radius: 5px;}
                .tree-node {margin-left: 20px;position: relative;}
                .tree-node-header {cursor: pointer;padding: 5px;margin: 2px 0;border-radius: 3px;}
                .tree-node-header:hover {background-color: #e0e0e0;}
                .toggle-icon {display: inline-block;width: 20px;text-align: center;font-weight: bold;}
                .element-name {color: #2196F3;font-weight: bold;}
                .attribute {color: #FF9800;}
                .text-content {color: #4CAF50;margin-left: 20px;padding: 5px;background-color: #f0f0f0;border-radius: 3px;}
                .collapsed {display: none;}
            }
        </style>
        <script>
            function toggleNode(id) {
                const node = document.getElementById(id);
                if (!node) return;
                if (node.classList.contains('collapsed')) {
                    node.classList.remove('collapsed');
                } else {
                    node.classList.add('collapsed');
                }
            }
        </script>
        """

    def _add_line(self, line):
        if self.pretty:
            self.html_parts.append(line)
        else:
            self.html_parts.append(line.strip())

    def _generate_table_view(self):
        """Generate table view"""
        # Find all possible columns
        all_columns = set()
        records = []

        # Iterate through the child elements of the first level as records.
        if self.root_elements:
            records_data = self.root_elements[0].get("children", [])

            for record in records_data:
                flat_record = self._flatten_element(record)
                all_columns.update(flat_record.keys())
                records.append(flat_record)

        # sort column
        columns = sorted(all_columns)

        # Generate table
        self._add_line('<div style="overflow-x: auto;">')
        self._add_line("<table>")

        self._add_line("<thead>")
        self._add_line("<tr>")
        for col in columns:
            self._add_line(f"  <th>{escape(col)}</th>")
        self._add_line("</tr>")
        self._add_line("</thead>")

        self._add_line("<tbody>")
        for record in records:
            self._add_line("<tr>")
            for col in columns:
                value = record.get(col, "")
                if isinstance(value, dict):
                    value = str(value)
                self._add_line(f"  <td>{escape(str(value))}</td>")
            self._add_line("</tr>")
        self._add_line("</tbody>")
        self._add_line("</table>")
        self._add_line("</div>")

    def _flatten_element(self, element, prefix=""):
        """Flatten the nested elements to be dictionaries"""
        result = {}
        current_key = f"{prefix}/{element['name']}" if prefix else element["name"]

        if element["text"]:
            result[current_key] = element["text"]

        for attr_name, attr_value in element.get("attributes", {}).items():
            result[f"{current_key}@{attr_name}"] = attr_value

        # Handle child elements
        for child in element.get("children", []):
            child_result = self._flatten_element(child, current_key)
            result.update(child_result)

        return result

    def _generate_tree_view(self):
        """Generate tree view"""
        self._add_line(self._get_styles())
        self._add_line('<div class="tree">')

        for i, element in enumerate(self.root_elements):
            self._generate_tree_node(element, i)

        self._add_line("</div>")

    def _generate_tree_node(self, element, node_id, depth=0):
        """Recursive Spanning Tree Nodes"""
        if depth > self.max_depth:
            return

        # Deterministic, unique ids (hash() is randomized per process).
        self._node_counter += 1
        unique_id = f"node_{node_id}_{depth}_{self._node_counter}"

        # Node header
        attrs_str = ""
        if element.get("attributes"):
            attrs = ", ".join(
                f'{escape(str(k))}="{escape(str(v), quote=True)}"'
                for k, v in element["attributes"].items()
            )
            attrs_str = f' <span class="attribute">[{attrs}]</span>'

        self._add_line('<div class="tree-node">')
        self._add_line(
            f'  <div class="tree-node-header" onclick="toggleNode(\'{unique_id}\')">'
        )

        # Add expand/collapse icons
        if element.get("children"):
            self._add_line('    <span class="toggle-icon">▼</span>')
        else:
            self._add_line('    <span class="toggle-icon">•</span>')

        self._add_line(
            f'    <span class="element-name">&lt;{escape(str(element["name"]))}{attrs_str}&gt;</span>'
        )

        # If there is text content, display a preview.
        if element.get("text"):
            text_preview = element["text"][:50]
            if len(element["text"]) > 50:
                text_preview += "..."
            self._add_line(
                f'    <span class="text-content">{escape(text_preview)}</span>'
            )

        self._add_line("  </div>")

        # child nodes container
        if element.get("children"):
            self._add_line(f'  <div id="{unique_id}" class="tree-node-children">')
            for i, child in enumerate(element["children"]):
                self._generate_tree_node(child, f"{unique_id}_{i}", depth + 1)
            self._add_line("  </div>")

        self._add_line("</div>")

    @classmethod
    def parse(cls, xml_source: BytesIO, **kwargs) -> str:
        """
        Args:
            xml_source: XML source (file path, BinaryIO, byte string, or string)
            kwargs:
                mode: conversion mode ('table', 'tree', 'auto')
                max_depth: Maximum depth of tree pattern

        Returns: HTML string
        """
        mode = kwargs.get("mode", "tree")
        max_depth = kwargs.get("max_depth", 10)
        try:
            handler = XMLToHTMLHandler(mode=mode, max_depth=max_depth)
            parser = xml.sax.make_parser()
            parser.setContentHandler(handler)
            try:
                from xml.sax.handler import feature_external_ges

                parser.setFeature(feature_external_ges, False)
            except Exception:
                pass  # Feature unsupported by this parser; expat is non-validating.
            parser.parse(xml_source)
            return handler.to_html()

        except xml.sax.SAXException as e:
            return f"""
                    <div class="error">
                        <h2>XML parse error</h2>
                        <p>{escape(str(e))}</p>
                    </div>
                    """

    def to_html(self) -> str:
        """Get the generated HTML string (generating it on first use)."""
        if not self.html_parts:
            if self.mode in ("table", "tree"):
                self.auto_detect_mode = self.mode
            else:
                self.auto_detect_mode = self._detect_best_mode()
            self._generate_html()
        return "\n".join(self.html_parts)
