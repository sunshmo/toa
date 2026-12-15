import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

try:
    import numpy as np
    _numpy_available = True
except ImportError:
    _numpy_available = False

try:
    from paddleocr import PaddleOCR
    _paddleocr_available = True
except ImportError:
    _paddleocr_available = False

try:
    import easyocr
    _easyocr_available = True
except ImportError:
    _easyocr_available = False

try:
    import pytesseract
    _tesseract_available = True
except ImportError:
    _tesseract_available = False


@dataclass(frozen=True, kw_only=True)
class OcrResult:
    text: str
    bbox: tuple[int, int, int, int] # x1, y1, x2, y2
    confidence: float


class OcrEngine:
    def __init__(self, engine_name: str = "paddle", lang: str = "ch") -> None:
        """
        Args:
            engine_name: paddle or easyocr or tesseract.
        """
        self.engine_name: str = engine_name
        self.lang: str = lang
        self.engine = None
        self._ready: bool = False

    @classmethod
    def is_available(cls) -> bool:
        return _paddleocr_available or _easyocr_available or _tesseract_available

    @property
    def ready(self) -> bool:
        return self._ready

    def init_engine(self):
        if self._ready:
            logger.debug("OCR engine already initialized")
            return

        lang = self.lang.lower().strip()

        if self.engine_name == "paddle":
            try:
                self.engine = PaddleOCR(lang=lang)
                self._ready = True
            except Exception as e:
                self._ready = False
                logger.warning("PaddleOCR initialization failed: %s", e)

        elif self.engine_name == 'easyocr':
            lang_map = {'ch': ['ch_sim', 'en'], 'en': ['en']}
            self.engine = easyocr.Reader(
                lang_map.get(lang, ['en']),
                gpu=False,
                # model_storage_directory='./models'
            )
            self._ready = True

        elif self.engine_name == 'tesseract':
            self.engine = 'tesseract'
            self._ready = True
        else:
            self._ready = False

    def extract_text(
        self, image_array: np.ndarray
    ) -> list[OcrResult]:
        results: list[OcrResult] = []

        if not self.engine:
            raise RuntimeError("OCR engine not initialized")

        if self.engine_name == "paddle":
            for result in self.engine.predict(image_array):
                if result is None:
                    continue
                rec_texts = result.get("rec_texts", [])
                rec_scores = result.get("rec_scores", [])
                rec_polys = result.get("rec_polys", [])

                for i, text in enumerate(rec_texts):
                    if text is None or not text.strip():
                        continue

                    poly = rec_polys[i]

                    x1 = min(p[0] for p in poly)
                    y1 = min(p[1] for p in poly)
                    x2 = max(p[0] for p in poly)
                    y2 = max(p[1] for p in poly)

                    results.append(OcrResult(
                        text=text,
                        bbox=(x1, y1, x2, y2),
                        confidence=rec_scores[i],
                    ))

        elif self.engine_name == 'easyocr':
            texts = self.engine.readtext(image_array)
            for (bbox, text, conf) in texts:
                x_cords = [p[0] for p in bbox]
                y_cords = [p[1] for p in bbox]
                results.append(OcrResult(
                    text=text,
                    bbox=(min(x_cords), min(y_cords), max(x_cords), max(y_cords)),
                    confidence=float(conf),
                ))

        elif self.engine_name == 'tesseract':
            data = pytesseract.image_to_data(image_array, output_type=pytesseract.Output.DICT)
            n_boxes = len(data['text'])
            for i in range(n_boxes):
                text = data['text'][i].strip()
                if text and int(data['conf'][i]) > 30:
                    x, y, w, h = data['left'][i], data['top'][i], data['width'][i], data['height'][i]
                    results.append(OcrResult(
                        text=text,
                        bbox=(x, y, x + w, y + h),
                        confidence=float(data['conf'][i]) / 100,
                    ))

        return results
