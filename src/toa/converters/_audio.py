from html import escape as html_escape
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..engines import SpeechText, VoskRecognise, html_converter
from ..utils import InputInfo, OutputInfo


class AudioConverter(BaseConverter):
    """Converter audio content to HTML"""

    def __init__(self) -> None:
        super().__init__()

    @property
    def check_dependencies(self) -> bool:
        return VoskRecognise.is_available()

    @property
    def mime_types(self) -> list[str]:
        """
        `audio/webm`: pure audio
        """
        return [
            "audio/x-wav",
            "audio/mpeg",
            "audio/ogg",
            "audio/flac",
            "audio/amr",
            "audio/mp4",
            "audio/mpeg",
            "audio/webm",
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".wav", ".mp3", ".ogg", ".flac", ".amr", ".m4a", ".mpga"]

    @classmethod
    def get_results(
        cls,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> list[SpeechText]:
        """Obtain speech recognition results"""
        rec = VoskRecognise(language=input_info.language or "en", **kwargs)

        return rec.from_binary(input_stream)

    def to_html(
        self,
        results: list[SpeechText],
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> str:
        source_url = html_escape(
            str(output_info.source_url) if output_info and output_info.source_url else "",
            quote=True,
        )
        mime_type = html_escape(
            input_info.mime_type or self.mime_types[0], quote=True
        )
        html_parts = ["<audio controls preload='metadata'>",
                      f"<source src='{source_url}' type='{mime_type}'>",
                      "Your browser does not support the audio element.</audio>"]

        if results:
            # Transcripts are plain text, not markup; the shared renderer
            # escapes embedded raw HTML by default.
            content = "".join(str(item.text) for item in results)
            html_parts.append(
                f'<div class="audio-content">{html_converter(content)}</div>'
            )

        return "".join(html_parts)

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        try:
            # Get recognition results
            results = self.get_results(input_stream, input_info, output_info, **kwargs)

            html_content = self.to_html(results, input_info, output_info, **kwargs)

            return ConversionResult(content=html_content)

        except Exception as e:
            raise e
