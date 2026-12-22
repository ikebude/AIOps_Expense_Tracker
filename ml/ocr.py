"""Receipt photos to text with Tesseract OCR. Optional: off unless installed and switched on.

Install on the server with ``pip install -r requirements-ocr.txt`` plus the Tesseract program
(``apt-get install tesseract-ocr``), then set RECEIPT_OCR=1. Without both, the photo endpoint
answers 503 and pasted receipt text still works.

Photos are read in memory and never stored.
"""

from __future__ import annotations

import base64
import binascii
import io
import os

from fastapi import HTTPException

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_BASE64_CHARS = (MAX_IMAGE_BYTES * 4) // 3 + 8
MAX_PIXELS = 40_000_000  # refuses decompression bombs (a tiny file that unpacks to a huge image)
_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")


def enabled() -> bool:
    return os.environ.get("RECEIPT_OCR", "").strip().lower() in ("1", "true", "yes")


def decode_image(image_base64: str) -> bytes:
    data = image_base64.split(",", 1)[1] if image_base64.startswith("data:") else image_base64
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "The photo isn't valid base64") from None
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "The photo is over 5 MB")
    if not raw.startswith(_SIGNATURES):
        raise HTTPException(415, "Send a JPEG or PNG photo")
    return raw


def _ocr(raw: bytes) -> str:  # pragma: no cover - needs Tesseract, exercised on servers that have it
    from PIL import Image
    import pytesseract

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            gray = img.convert("L")
    except Image.DecompressionBombError:
        raise HTTPException(413, "The photo is too large to read") from None
    except OSError:
        raise HTTPException(422, "The photo couldn't be opened") from None
    return pytesseract.image_to_string(gray, timeout=20)


def image_to_text(image_base64: str) -> str:
    if not enabled():
        raise HTTPException(503, "Reading receipt photos isn't switched on for this server; paste the text instead")
    raw = decode_image(image_base64)
    try:
        text = _ocr(raw)
    except ImportError:
        raise HTTPException(503, "Receipt photo reading isn't installed on this server; paste the text instead") from None
    except RuntimeError:  # pytesseract raises RuntimeError on its timeout
        raise HTTPException(504, "Reading the photo took too long; try a smaller or clearer photo") from None
    return text.strip()
