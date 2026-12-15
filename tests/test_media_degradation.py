"""Degradation-path tests for media engines (vosk / OCR / video).

These cover the no-dependency-installed behavior: availability flags,
uninitialized engines, missing ffmpeg, and pure data-class round trips.
Real recognition is intentionally not exercised (no models in CI).
"""

import io
import subprocess

import pytest

from toa import InputInfo, Toa
from toa._error import ConversionFailedError

# ---------------------------------------------------------------------------
# VOSK
# ---------------------------------------------------------------------------


def test_vosk_availability_flag_matches_importability():
    from toa.engines import _vosk as vosk_module

    assert vosk_module.VoskRecognise.is_available() is vosk_module._vosk_available


def test_speech_text_round_trip():
    from toa.engines import SpeechText

    item = SpeechText(text="hello", start=1.5, end=3.0)
    assert SpeechText.from_dict(item.to_dict()) == item


def test_download_model_unknown_language():
    from toa.engines._vosk import download_model

    with pytest.raises(FileNotFoundError):
        download_model("xx")


def test_download_model_existing_directory_short_circuits(tmp_path, monkeypatch):
    from toa.engines._vosk import download_model

    monkeypatch.setenv("HOME", str(tmp_path))
    model_dir = tmp_path / "vosk" / "models" / "vosk-model-en-us-0.22"
    model_dir.mkdir(parents=True)

    # Already downloaded: must return the path without any network access.
    assert download_model("en") == str(model_dir)


def test_check_ffmpeg_detects_missing_binary(monkeypatch):
    from toa.engines import _vosk as vosk_module

    def _raise(*args, **kwargs):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(vosk_module.subprocess, "run", _raise)
    assert vosk_module.VoskRecognise._check_ffmpeg() is False


def test_check_ffmpeg_success(monkeypatch):
    from toa.engines import _vosk as vosk_module

    monkeypatch.setattr(
        vosk_module.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0)
    )
    assert vosk_module.VoskRecognise._check_ffmpeg() is True


def test_recognise_without_ffmpeg_returns_empty(monkeypatch):
    from toa.engines._vosk import VoskRecognise

    # Explicit model_path avoids the eager model download in __init__.
    rec = VoskRecognise(model_path="/nonexistent/model")
    monkeypatch.setattr(
        VoskRecognise, "_check_ffmpeg", staticmethod(lambda: False)
    )
    assert rec.from_media("whatever.mp4") == []
    assert rec.from_binary(io.BytesIO(b"audio-bytes")) == []


def test_audio_converter_unavailable_without_vosk():
    from toa.converters._audio import AudioConverter

    if AudioConverter().check_dependencies:
        pytest.skip("vosk is installed in this environment")
    with pytest.raises(ConversionFailedError) as excinfo:
        Toa().convert(io.BytesIO(b"fake mp3"), InputInfo(extension=".mp3"))
    assert isinstance(excinfo.value.__cause__, ModuleNotFoundError)


# ---------------------------------------------------------------------------
# OCR engine
# ---------------------------------------------------------------------------


def test_ocr_availability_matches_flags():
    from toa.engines import _ocr as ocr_module

    expected = (
        ocr_module._paddleocr_available
        or ocr_module._easyocr_available
        or ocr_module._tesseract_available
    )
    assert ocr_module.OcrEngine.is_available() is expected


def test_ocr_extract_without_init_raises():
    from toa.engines import OcrEngine

    engine = OcrEngine()
    assert engine.ready is False
    with pytest.raises(RuntimeError, match="not initialized"):
        engine.extract_text(object())


def test_ocr_unknown_engine_name_stays_unready():
    from toa.engines import OcrEngine

    engine = OcrEngine(engine_name="bogus")
    engine.init_engine()
    assert engine.ready is False
    assert engine.engine is None


def test_ocr_double_init_is_noop():
    from toa.engines import OcrEngine

    engine = OcrEngine(engine_name="bogus")
    sentinel = object()
    engine.engine = sentinel
    engine._ready = True
    engine.init_engine()
    assert engine.engine is sentinel


def test_ocr_extract_with_unknown_engine_returns_empty():
    from toa.engines import OcrEngine

    engine = OcrEngine(engine_name="bogus")
    engine.engine = object()  # pretend initialized
    assert engine.extract_text(object()) == []


def test_ocr_paddle_init_failure_is_swallowed():
    import importlib.util

    if importlib.util.find_spec("paddleocr") is not None:
        pytest.skip("paddleocr installed; init would download models")
    from toa.engines import OcrEngine

    engine = OcrEngine(engine_name="paddle")
    engine.init_engine()  # must log and stay unready, not raise
    assert engine.ready is False


# ---------------------------------------------------------------------------
# Video converter data classes and degradation
# ---------------------------------------------------------------------------


def test_video_check_dependencies_reflects_availability():
    from toa.converters import _video as video_module

    expected = video_module._cv2_available and video_module.OcrEngine().is_available()
    assert video_module.VideoConverter().check_dependencies is expected


def test_video_converter_unavailable_without_deps():
    from toa.converters._video import VideoConverter

    if VideoConverter().check_dependencies:
        pytest.skip("cv2 + OCR available in this environment")
    with pytest.raises(ConversionFailedError) as excinfo:
        Toa().convert(io.BytesIO(b"fake video"), InputInfo(extension=".mp4"))
    assert isinstance(excinfo.value.__cause__, ModuleNotFoundError)


def test_scene_text_json_round_trip_preserves_position():
    from toa.converters._video import SceneText, json_to_list, list_to_json

    # Distinct x1/y1/x2/y2 values catch coordinate mix-ups in to_dict.
    item = SceneText(text="sign", timestamp=2.5, position=(1, 2, 30, 4), score=0.9, frame_number=7)
    restored = json_to_list(list_to_json([item]))
    assert restored == [item]


def test_subtitle_dict_round_trip_preserves_position():
    from toa.converters._video import Subtitle

    sub = Subtitle(text="hello", start=1.0, end=4.0, type="scene", position=(1, 2, 30, 4))
    assert sub.to_dict()["position"] == {"x1": 1, "y1": 2, "x2": 30, "y2": 4}
    assert Subtitle.from_dict(sub.to_dict()) == sub

    no_pos = Subtitle(text="speech", start=0.0, end=1.0, type="speech")
    assert Subtitle.from_dict(no_pos.to_dict()) == no_pos


def test_merge_results_sorts_subtitles_by_start():
    from toa.converters._video import SceneText, _merge_results
    from toa.engines import SpeechText

    result = _merge_results(
        "content",
        [SpeechText(text="later speech", start=10.0, end=12.0)],
        [SceneText(text="early scene", timestamp=1.0, position=(0, 0, 5, 5), score=1.0, frame_number=0)],
    )
    assert [s.type for s in result.subtitles] == ["scene", "speech"]
    assert result.subtitles[0].end == 3.0  # scene timestamp + 2s window


def test_extract_scene_text_without_ready_ocr_returns_empty():
    from toa.converters._video import VideoConverter

    converter = VideoConverter()
    assert converter.ocr.ready is False
    assert converter.extract_scene_text(io.BytesIO(b"fake"), InputInfo(extension=".mp4")) == []


def test_video_stop_without_capture_is_noop():
    from toa.converters._video import VideoConverter

    VideoConverter().stop()  # must not raise
