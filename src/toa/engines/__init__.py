"""Lazy engine exports.

Engines pull in optional/heavy dependencies (pdfplumber, vosk, OCR
libraries, ...). Loading them through module ``__getattr__`` (PEP 562)
keeps ``from toa.engines import code_preview`` cheap and avoids paying
the import cost - or import failures - for engines a caller never uses.
"""

import importlib

_LAZY_IMPORTS: dict[str, str] = {
    "code_preview": "._code",
    "NCXParser": "._epub",
    "EpubToSingleHtmlConverter": "._epub",
    "FTPStreamWrapper": "._ftp",
    "get_html_converter": "._html",
    "html_converter": "._html",
    "render_markdown": "._html",
    "get_http_stream": "._http",
    "aget_http_stream": "._http",
    "get_response_stream_info": "._http",
    "MSGParser": "._msg",
    "OcrEngine": "._ocr",
    "OcrResult": "._ocr",
    "PDFParser": "._pdf",
    "VoskRecognise": "._vosk",
    "SpeechText": "._vosk",
    "WebSocketStreamWrapper": "._websocket",
    "aget_ws_bytes": "._websocket",
    "XMLToHTMLHandler": "._xml",
}

__all__ = [
    "code_preview",
    "NCXParser",
    "EpubToSingleHtmlConverter",
    "FTPStreamWrapper",
    "get_html_converter",
    "html_converter",
    "render_markdown",
    "get_http_stream",
    "aget_http_stream",
    "get_response_stream_info",
    "MSGParser",
    "OcrEngine",
    "OcrResult",
    "PDFParser",
    "VoskRecognise",
    "SpeechText",
    "WebSocketStreamWrapper",
    "aget_ws_bytes",
    "XMLToHTMLHandler",
]


def __getattr__(name: str):
    module_name = _LAZY_IMPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(module_name, __package__)
    value = getattr(module, name)
    globals()[name] = value  # Cache for subsequent lookups.
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
