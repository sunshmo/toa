from __future__ import annotations

import html
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .._base_converter import BaseConverter, ConversionResult
from ..engines import OcrEngine, SpeechText
from ..utils import InputInfo, OutputInfo, dataclass_to_dict
from ._audio import AudioConverter

try:
    import cv2

    _cv2_available = True
except ImportError:
    _cv2_available = False

logger = logging.getLogger(__name__)


@dataclass
class SceneText:
    """Image text recognition results"""

    text: str
    timestamp: float  # second
    position: tuple[int, int, int, int]  # x1, y1, x2, y2
    score: float
    frame_number: int

    def to_dict(self) -> dict:
        x1, y1, x2, y2 = self.position
        return {
            "text": self.text,
            "timestamp": self.timestamp,
            "position": {
                "x1": int(x1),
                "y1": int(y1),
                "x2": int(x2),
                "y2": int(y2),
            },
            "score": self.score,
            "frame_number": self.frame_number,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SceneText:
        """restore from dictionary"""
        pos = data["position"]
        if isinstance(pos, dict):
            position = (pos["x1"], pos["y1"], pos["x2"], pos["y2"])
        else:
            position = tuple(pos)
        return cls(
            text=data["text"],
            timestamp=data["timestamp"],
            position=position,
            score=data["score"],
            frame_number=data["frame_number"],
        )


def list_to_json(results: list[SceneText]) -> str:
    data = [item.to_dict() for item in results]
    json_str = json.dumps(data, ensure_ascii=False)
    return json_str


def json_to_list(json_str: str) -> list[SceneText]:
    data = json.loads(json_str)
    return [SceneText.from_dict(item) for item in data]


@dataclass
class Subtitle:
    """Subtitle results (merged)"""

    text: str
    start: float
    end: float
    type: str  # "speech", "scene", "embedded"
    position: tuple[int, int, int, int] | None = None  # x1, y1, x2, y2

    def to_dict(self) -> dict:
        if self.position is None:
            return {
                "text": self.text,
                "start": self.start,
                "end": self.end,
                "position": None,
                "type": self.type,
            }

        x1, y1, x2, y2 = self.position
        return {
            "text": self.text,
            "start": self.start,
            "end": self.end,
            "position": {
                "x1": int(x1),
                "y1": int(y1),
                "x2": int(x2),
                "y2": int(y2),
            },
            "type": self.type,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Subtitle:
        """restore from dictionary"""
        pos = data["position"]
        if isinstance(pos, dict):
            position = (pos["x1"], pos["y1"], pos["x2"], pos["y2"])
        elif pos is None:
            position = None
        else:
            position = tuple(pos)
        return cls(
            text=data["text"],
            start=data["start"],
            end=data["end"],
            position=position,
            type=data["type"],
        )


@dataclass
class VideoResult:
    content: str
    speech_results: list[SpeechText]
    scene_results: list[SceneText]
    subtitles: list[Subtitle]


def _merge_results(
    content: str, speech_results: list[SpeechText], scene_results: list[SceneText]
) -> VideoResult:
    subtitles: list[Subtitle] = []

    # speech text
    for speech in speech_results:
        subtitles.append(
            Subtitle(
                text=speech.text,
                start=speech.start,
                end=speech.end,
                type="speech",
            )
        )

    # scene text
    for scene in scene_results:
        subtitles.append(
            Subtitle(
                text=scene.text,
                start=scene.timestamp,
                end=scene.timestamp + 2.0,  # simple handling
                type="scene",
                position=scene.position,
            )
        )

    # sort by start time
    subtitles.sort(key=lambda x: x.start)

    return VideoResult(
        content=content,
        speech_results=speech_results,
        scene_results=scene_results,
        subtitles=subtitles,
    )


class VideoConverter(BaseConverter):
    """Converter video content to HTML"""

    def __init__(self, ocr: OcrEngine | None = None) -> None:
        super().__init__()
        self.ocr = ocr or OcrEngine()
        self._video_capture: cv2.VideoCapture | None = None

        self.speech_results: list[SpeechText] = []
        self.scene_results: list[SceneText] = []
        self.html_content: str = ""

    @property
    def check_dependencies(self) -> bool:
        return _cv2_available and self.ocr.is_available()

    @property
    def mime_types(self) -> list[str]:
        """
        `application/ogg`: contains audio
        """
        return [
            "video/mp4",
            "video/webm",
            "video/x-flv",
            "video/quicktime",
            "video/x-matroska",
            "video/x-msvideo",
            "video/x-ms-wmv",
            "application/mxf",
            "application/ogg",
        ]

    @property
    def suffixes(self) -> list[str]:
        return [".mp4", ".webm", ".flv", ".mov", ".mkv", ".avi", ".wmv", ".mxf"]

    def convert(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> ConversionResult:
        original_pos = input_stream.tell()
        try:
            self.ocr.init_engine()

            html_parts = []

            # Voice
            # if ignore_audio is False:
            # Audio content processing
            audio_converter = AudioConverter()
            speech_results = audio_converter.get_results(
                input_stream,
                input_info,
                **{
                    **kwargs,
                    "mime_type": "audio/mpeg",
                },
            )
            self.speech_results = speech_results
            input_stream.seek(original_pos)
            # audio_html = AudioConverter.to_html(speech_results, input_info, **{
            #     **kwargs,
            #     'external_url': audio_url,
            #     'mime_type': audio_mime_type,
            # })
            # html_parts.append(audio_html)

            # screen content
            html_parts.append("<video controls preload='metadata' playsinline>")
            source_url = html.escape(
                str(output_info.source_url) if output_info and output_info.source_url else "",
                quote=True,
            )
            mime_type = html.escape(input_info.mime_type or "", quote=True)
            html_parts.append(
                f"<source src='{source_url}' type='{mime_type}'>"
            )
            html_parts.append(
                "Your browser does not support the video element.</video>"
            )

            scene_results = self.extract_scene_text(
                input_stream, input_info, output_info, **kwargs
            )
            self.scene_results = scene_results

            if scene_results:
                content = html.escape(json.dumps(dataclass_to_dict(scene_results)))
                html_parts.append(f'<pre class="scene-texts">{content}</pre>')

            html_content = "".join(html_parts)
            self.html_content = html_content

            # return VideoResult?
            return ConversionResult(content=html_content)

        except Exception as e:
            raise e

    def get_result(self) -> VideoResult:
        """
        Get the final result

        Returns：
            speech_results: speech text
            scene_results: scene text
            subtitles: Synthesized subtitles
        """
        subtitles: list[Subtitle] = []

        # speech text
        for speech in self.speech_results:
            subtitles.append(
                Subtitle(
                    text=speech.text,
                    start=speech.start,
                    end=speech.end,
                    type="speech",
                )
            )

        # scene text
        for scene in self.scene_results:
            subtitles.append(
                Subtitle(
                    text=scene.text,
                    start=scene.timestamp,
                    end=scene.timestamp + 2.0,  # simple handling
                    type="scene",
                    position=scene.position,
                )
            )

        # sort by start time
        subtitles.sort(key=lambda x: x.start)

        return _merge_results(
            content=self.html_content,
            speech_results=self.speech_results,
            scene_results=self.scene_results,
        )

    def extract_scene_text(
        self,
        input_stream: BinaryIO,
        input_info: InputInfo,
        output_info: OutputInfo | None = None,
        **kwargs,
    ) -> list[SceneText]:
        """Extracting text from video footage"""
        import tempfile

        video_path = None

        frame_interval = output_info.frame_interval if output_info else 1.0
        logger.info(
            "Text extraction from start screen (every %s seconds)...", frame_interval
        )

        results: list[SceneText] = []

        try:
            if not self.ocr.ready:
                logger.warning("OCR engine unavailable")
                return results

            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=True) as tmp_file:
                while True:
                    chunk = input_stream.read(4096)
                    if not chunk:
                        break
                    tmp_file.write(chunk)
                tmp_file.flush()

                video_path = Path(tmp_file.name)

            if not video_path:
                raise FileNotFoundError(f"Video file not found: {video_path}")

            cap = cv2.VideoCapture(str(video_path))
            self._video_capture = cap
            fps = cap.get(cv2.CAP_PROP_FPS)
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

            # Process once every specified number of frames to avoid excessive repetition (e.g., 1 frame per second).
            frame_step = max(1, int(fps * frame_interval))  # Ensure at least 1
            frame_count = 0
            processed = 0

            logger.info(
                "Video Information - Total Frames: %s, FPS: %.2f, Frame Interval: %s",
                total_frames,
                fps,
                frame_step,
            )

            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                # Process by interval
                if frame_count % frame_step == 0:
                    timestamp = frame_count / fps
                    texts = self.ocr.extract_text(frame)

                    for item in texts:
                        results.append(
                            SceneText(
                                text=item.text,
                                timestamp=timestamp,
                                position=item.bbox,
                                score=item.confidence,
                                frame_number=frame_count,
                            )
                        )

                    processed += 1
                    if processed % 10 == 0:
                        logger.info(
                            "Progress: %s/%s frames (%s%%), Text found at %s",
                            frame_count,
                            total_frames,
                            f"{frame_count / total_frames * 100:.1f}"
                            if total_frames
                            else "0.0",
                            len(results),
                        )

                frame_count += 1

            # Release video capture
            if cap:
                cap.release()

            logger.info(
                "Text extraction complete. A total of %s frames processed, %s text locations found.",
                processed,
                len(results),
            )

            return results
        finally:
            if video_path:
                video_path.unlink()

    def stop(self):
        logger.info("Stop signal received, processing is being halted.")

        if self._video_capture and self._video_capture.isOpened():
            self._video_capture.release()
            self._video_capture = None
