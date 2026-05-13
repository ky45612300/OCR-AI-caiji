import time
from copy import deepcopy
from typing import Dict


_LATEST_OCR_TEXT: Dict = {}


def set_latest_ocr_text(text: str, source_label: str = "", raw=None) -> None:
    global _LATEST_OCR_TEXT
    text = (text or "").strip()
    if not text:
        return
    _LATEST_OCR_TEXT = {
        "text": text,
        "source_label": source_label or "screenshot-ocr",
        "timestamp": time.time(),
        "raw": deepcopy(raw) if raw is not None else {},
    }


def get_latest_ocr_text() -> Dict:
    return deepcopy(_LATEST_OCR_TEXT)
