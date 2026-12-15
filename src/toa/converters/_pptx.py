from __future__ import annotations

import base64
import html
import logging
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..utils import InputInfo, OutputInfo

logger = logging.getLogger(__name__)

try:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
    from pptx.parts.image import Image

    _pptx_available = True
except ImportError:
    _pptx_available = False


def _is_picture(shape):
    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
        return True

    if shape.shape_type == MSO_SHAPE_TYPE.PLACEHOLDER:
        if hasattr(shape, "placeholder_format"):
            if hasattr(shape.placeholder_format, "type"):
                if shape.placeholder_format.type == PP_PLACEHOLDER.PICTURE:
                    return True

    if hasattr(shape, "image") and shape.image:
        return True

    if hasattr(shape, "_element"):
        tag = shape._element.tag
        if "pic" in tag or "picture" in tag:
            return True

    return False


def _is_table(shape):
    return shape.shape_type == MSO_SHAPE_TYPE.TABLE


def _convert_table_to_html(table):
    """table to HTML"""
    html_table = "<tr>\n"

    rows = list(table.rows) if hasattr(table, "rows") else []

    for row_idx, row in enumerate(rows):
        html_table += "  <tr>\n"
        cells = list(row.cells) if hasattr(row, "cells") else []

        for cell in cells:
            cell_text = cell.text if hasattr(cell, "text") else ""
            if row_idx == 0:
                html_table += f"    <th>{html.escape(cell_text)}</th>\n"
            else:
                html_table += f"    <td>{html.escape(cell_text)}</td>\n"
        html_table += "  </tr>\n"

    html_table += "</table>\n"
    return html_table


def _convert_chart_to_html(chart):
    """chart to HTML"""
    try:
        html_output = '<div class="chart">\n'

        title_text = "Chart"
        if hasattr(chart, "has_title") and chart.has_title:
            if hasattr(chart, "chart_title"):
                if hasattr(chart.chart_title, "text_frame"):
                    if chart.chart_title.text_frame:
                        title_text += (
                            f": {html.escape(chart.chart_title.text_frame.text)}"
                        )

        html_output += f"<h3>{title_text}</h3>\n"

        data = []
        category_names = []
        series_names = []
        series_values = []

        if hasattr(chart, "plots") and len(chart.plots) > 0:
            plot = chart.plots[0]
            if hasattr(plot, "categories"):
                categories = plot.categories
                if categories:
                    category_names = [getattr(c, "label", str(c)) for c in categories]

        if hasattr(chart, "series"):
            for series in chart.series:
                series_names.append(getattr(series, "name", "Series"))
                if hasattr(series, "values"):
                    series_values.append(list(series.values))

        if category_names and series_values:
            data.append(["Category"] + series_names)
            for idx, category in enumerate(category_names):
                row = [category]
                for _s_idx, values in enumerate(series_values):
                    if idx < len(values):
                        row.append(values[idx])
                    else:
                        row.append("")
                data.append(row)

        if data:
            html_output += "<tr>\n"
            for i, row in enumerate(data):
                html_output += "  <tr>\n"
                for cell in row:
                    if i == 0:
                        html_output += f"    <th>{html.escape(str(cell))}</th>\n"
                    else:
                        html_output += f"    <td>{html.escape(str(cell))}</td>\n"
                html_output += "  </tr>\n"
            html_output += "</table>\n"

        html_output += "</div>\n"
        return html_output

    except Exception as e:
        logger.warning("Convert chart to html error: %s", e)
        return '<div class="chart">[Chart data unavailable]</div>\n'


def _process_shape(shape):
    content_html = []

    shape_type = shape.shape_type

    # Pictures
    if _is_picture(shape):
        alt_text = getattr(shape, "name", "image")

        if hasattr(shape, "image"):
            image = shape.image
        elif hasattr(shape, "_element"):
            for rel in shape.part.rels.values():
                if isinstance(rel._target_part, Image):
                    image = rel._target_part
                    break
            else:
                return content_html
        else:
            return content_html

        blob = image.blob
        content_type = getattr(image, "content_type", "image/png")
        b64_string = base64.b64encode(blob).decode("utf-8")
        content_html.append(
            f'<img src="data:{content_type};base64,{b64_string}" alt="{html.escape(alt_text)}">\n'
        )

    # Tables
    if shape.has_table:
        content_html.append("<table>")
        for row in shape.table.rows:
            content_html.append("<tr>")
            for cell in row.cells:
                content_html.append(f"<td>{html.escape(cell.text)}</td>")
            content_html.append("</tr>")
        content_html.append("</table>")

    # Charts
    if hasattr(shape, "has_chart") and shape.has_chart:
        content_html.append(_convert_chart_to_html(shape.chart))

    # Text areas
    elif shape.has_text_frame:
        text = shape.text_frame.text.strip()
        if text:
            paragraphs = shape.text_frame.paragraphs
            if paragraphs and len(paragraphs) == 1:
                content_html.append(f'<h3 class="text-box">{html.escape(text)}</h3>')
            else:
                content_html.append(
                    f'<div class="text-box">{html.escape(text).replace(chr(11), "<br>")}</div>'
                )

    # Group Shapes
    if shape_type == MSO_SHAPE_TYPE.GROUP:
        if hasattr(shape, "shapes"):
            sorted_shapes = sorted(
                shape.shapes,
                key=lambda x: (
                    getattr(x, "top", float("-inf")) or float("-inf"),
                    getattr(x, "left", float("-inf")) or float("-inf"),
                ),
            )
            for subshape in sorted_shapes:
                content_html.extend(_process_shape(subshape))

    return content_html


class PptxConverter(BaseConverter):
    """Converter pptx content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return _pptx_available

    @property
    def mime_types(self) -> list[str]:
        return [
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".pptx", ".pptm"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        try:
            html_content = self._convert(input_stream, output_info, **kwargs)

            return ConversionResult(
                content=html_content,
            )

        except Exception as e:
            raise e

    def _convert(
        self, input_stream: BinaryIO, output_info: OutputInfo | None = None, **kwargs
    ) -> str:
        presentation = Presentation(input_stream)
        html_parts = []
        slide_num = 0

        for slide in presentation.slides:
            slide_num += 1
            html_parts.append('<div class="slide">\n')
            html_parts.append(f'<div class="slide-number">Slide {slide_num}</div>\n')

            if hasattr(slide, "shapes") and hasattr(slide.shapes, "title"):
                pass

            sorted_shapes = sorted(
                slide.shapes,
                key=lambda x: (
                    getattr(x, "top", float("-inf")) or float("-inf"),
                    getattr(x, "left", float("-inf")) or float("-inf"),
                ),
            )

            for shape in sorted_shapes:
                html_parts.extend(_process_shape(shape))

            # Notes
            if hasattr(slide, "has_notes_slide") and slide.has_notes_slide:
                html_parts.append('<div class="notes">\n')
                html_parts.append("<strong>Notes:</strong><br>\n")
                if hasattr(slide.notes_slide, "notes_text_frame"):
                    notes_frame = slide.notes_slide.notes_text_frame
                    if notes_frame is not None and hasattr(notes_frame, "text"):
                        html_parts.append(f"<p>{html.escape(notes_frame.text)}</p>\n")
                html_parts.append("</div>\n")

            html_parts.append("</div>\n")

        return "".join(html_parts)
