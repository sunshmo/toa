from __future__ import annotations

import json
import logging
import subprocess
import threading
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

try:
    from vosk import KaldiRecognizer, Model

    _vosk_available = True
except ImportError:
    _vosk_available = False

logger = logging.getLogger(__name__)


def download_model(language: str) -> str:
    language_map = {
        "cn": "vosk-model-cn-0.22",
        "en": "vosk-model-en-us-0.22",
        "es": "vosk-model-es-0.42",
        "fr": "vosk-model-fr-0.22",
        "de": "vosk-model-de-0.21",
        "ja": "vosk-model-ja-0.22",
        "ru": "vosk-model-ru-0.42",
    }

    model_name = language_map.get(language)

    if not model_name:
        raise FileNotFoundError(f"Model {language} not found")

    # Model storage path
    base_dir = Path.home() / "vosk" / "models"
    model_dir = base_dir / model_name
    zip_file_path = base_dir / f"{model_name}.zip"

    url = f"https://alphacephei.com/vosk/models/{model_name}.zip"

    if not model_dir.exists():
        base_dir.mkdir(parents=True, exist_ok=True)

        try:
            urllib.request.urlretrieve(url, zip_file_path)

            with zipfile.ZipFile(zip_file_path, "r") as zip_ref:
                zip_ref.extractall(base_dir)

        except Exception as e:
            logger.warning("Error during model download or decompression: %s", e)
            raise e

        finally:
            if zip_file_path.exists():
                zip_file_path.unlink()
    else:
        logger.debug("Speech model already exists: %s", model_dir)
        pass

    return str(model_dir)


@dataclass
class SpeechText:
    """audio recognition text"""
    text: str
    start: float
    end: float

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "start": self.start,
            "end": self.end,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SpeechText:
        return cls(
            text=data["text"],
            start=data["start"],
            end=data["end"],
        )


class VoskRecognise:
    """The speech recognizer supports various input methods, including PCM binary streams, URLs, and files."""
    _model_cache: dict[str, Model] = dict()
    _model_lock = threading.Lock()

    def __init__(
        self,
        model_path: str | None = None,
        language: str = "en",
        sample_rate: int = 16000,
    ):
        """
        Args:
            language: source language
        """
        self.language = language
        self.model_path = model_path or download_model(language)
        self.sample_rate = sample_rate

        # callback
        self.on_partial_result: Callable | None = None  # Partial result callback

        # status control
        self.running = False
        self.ffmpeg_process: subprocess.Popen | None = None

    @classmethod
    def is_available(cls) -> bool:
        return _vosk_available

    def get_recognizer(self):
        """Initialize the model and recognizer"""

        # Ensure the model is loaded once
        if self.language not in self.__class__._model_cache:
            with self.__class__._model_lock:
                if self.language not in self.__class__._model_cache:
                    model_path = download_model(self.language)
                    self.__class__._model_cache[self.language] = Model(model_path)

        # Each instance creates its own recognizer.
        try:
            model = self.__class__._model_cache[self.language]
            rec = KaldiRecognizer(model, self.sample_rate)
            rec.SetWords(True)

            return rec
        except Exception as e:
            logger.warning("Failed to initialize recognizer: %s", e)
            raise e

    def _transcribe(self, rec: KaldiRecognizer) -> list[SpeechText]:
        if self.ffmpeg_process is None:
            return []

        if self.ffmpeg_process.stdout is None:
            return []

        try:
            while self.running:
                pcm_chunk = self.ffmpeg_process.stdout.read(4000)
                if not pcm_chunk:
                    logger.debug("Transcribe processing completed")
                    break

                if rec.AcceptWaveform(pcm_chunk):
                    # Get the current text fragments in real time
                    partial = json.loads(rec.PartialResult())
                    if callable(self.on_partial_result):
                        self.on_partial_result(partial)

            final_result = json.loads(rec.FinalResult())
            final_text = final_result.get("text", "").strip()
            words = final_result.get("result", [])

            full_text_parts: list[SpeechText] = []
            if final_text:
                if words:
                    start = words[0].get("start", 0)
                    end = words[-1].get("end", 0)
                else:
                    start = end = 0
                full_text_parts.append(
                    SpeechText(
                        text=final_text,
                        start=start,
                        end=end,
                    )
                )
            return full_text_parts

        except Exception as e:
            _, stderr_data = self.ffmpeg_process.communicate()
            error_msg = stderr_data.decode("utf-8", errors="ignore")
            logger.warning("Transcribe processing error: %s | ffmpeg log: %s", e, error_msg)
            return []
        finally:
            self._cleanup()

    def stop(self):
        self.running = False

    def _cleanup(self):
        """clear"""
        if self.ffmpeg_process:
            if self.ffmpeg_process.poll() is None:
                self.ffmpeg_process.terminate()
                try:
                    self.ffmpeg_process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.ffmpeg_process.kill()
                    self.ffmpeg_process.wait()
            self.ffmpeg_process = None

    @staticmethod
    def _check_ffmpeg() -> bool:
        """Check if ffmpeg is available"""
        try:
            subprocess.run(
                ["ffmpeg", "-version"], capture_output=True, check=True, timeout=5
            )
            return True
        except (
            subprocess.CalledProcessError,
            FileNotFoundError,
            subprocess.TimeoutExpired,
        ):
            logger.warning("ffmpeg not found, please install it first.")
            return False

    def from_media(self, media_path: str) -> list[SpeechText]:
        """
        Convert media files or streams
        """
        if not self._check_ffmpeg():
            return []

        rec = self.get_recognizer()

        logger.info("Processing media: %s", media_path)

        cmd = [
            "ffmpeg",
            "-i",
            media_path,
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ar",
            str(self.sample_rate),
            "-ac",
            "1",
            "-f",
            "s16le",
            "-loglevel",
            "error",
            "-",
        ]

        self.ffmpeg_process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        self.running = True

        return self._transcribe(rec)

    def from_binary(self, input_stream: BinaryIO, sample_rate: int = 16000):
        if not self._check_ffmpeg():
            return []

        rec = self.get_recognizer()

        command = [
            "ffmpeg",
            "-i",
            "pipe:0",  # Read the raw compressed stream from stdin
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ar",
            str(sample_rate),
            "-ac",
            "1",  # mono
            "-f",
            "s16le",  # Forced output format to raw PCM 16bit
            "pipe:1",  # Output the PCM stream to stdout
            "-loglevel",
            "error",
        ]

        # Start the ffmpeg child process and enable bidirectional pipes.
        self.ffmpeg_process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=10**6
        )

        self.running = True

        # Start a background thread to input data into ffmpeg.
        feeder_thread = threading.Thread(
            target=_feed_ffmpeg_stdin, args=(self.ffmpeg_process, input_stream)
        )
        # Protect the thread to prevent deadlock when the main thread crashes.
        feeder_thread.daemon = True
        feeder_thread.start()

        return self._transcribe(rec)


def _feed_ffmpeg_stdin(process, binary_io_stream, chunk_size=64 * 1024):
    """
    Background thread function: Reads the raw audio stream in chunks and writes it to ffmpeg's standard input.
    """
    try:
        while True:
            # Read only 64KB of compressed data (such as raw mp3/wav data) from a large file at a time.
            chunk = binary_io_stream.read(chunk_size)
            if not chunk:
                break
            process.stdin.write(chunk)
            process.stdin.flush()
    except (OSError, ValueError):
        # ?? Capture situations such as normal or abnormal exits such as the pipeline being closed.
        pass
    finally:
        try:
            process.stdin.close()
        except Exception as e:
            logger.warning("Write stream error: %s", e)
            pass
