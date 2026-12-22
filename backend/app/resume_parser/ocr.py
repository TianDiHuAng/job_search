"""Optional OCR helpers for images and scanned PDFs.

Heavy third-party imports live inside the functions so importing this module is
always safe, even when ``pytesseract``/PyMuPDF/the ``tesseract`` binary are not
installed. Callers detect availability via :func:`ocr_available` or by catching
:class:`OcrUnavailable`.
"""

from __future__ import annotations

from io import BytesIO

MAX_OCR_PAGES = 10
MAX_OCR_CHARS = 80_000

_OCR_LANG = "chi_sim+eng"

_OCR_UNAVAILABLE_MESSAGE = "OCR 不可用：缺少 pytesseract 或 tesseract 可执行文件"


class OcrUnavailable(Exception):
    """Raised when OCR was requested but this environment cannot run it."""

    def __init__(self, message: str = _OCR_UNAVAILABLE_MESSAGE) -> None:
        super().__init__(message)


def ocr_available() -> bool:
    """Return ``True`` only when ``pytesseract`` and the ``tesseract`` binary exist."""
    try:
        import pytesseract  # noqa: F401
    except Exception:
        return False
    import shutil

    return shutil.which("tesseract") is not None


def ocr_image_bytes(content: bytes) -> str:
    """Extract text from a single image, raising :class:`OcrUnavailable` if needed.

    Parse failures surface as ``ValueError`` so the caller can map them to a safe
    user-facing message without leaking internals.
    """
    if not ocr_available():
        raise OcrUnavailable()
    import pytesseract
    from PIL import Image

    try:
        with Image.open(BytesIO(content)) as image:
            image.load()
            text = pytesseract.image_to_string(image, lang=_OCR_LANG)
    except Exception as exc:
        raise ValueError("图片识别失败") from exc
    return text[:MAX_OCR_CHARS]


def ocr_pdf_bytes(content: bytes) -> str:
    """Rasterize up to :data:`MAX_OCR_PAGES` PDF pages and OCR each one."""
    if not ocr_available():
        raise OcrUnavailable()
    import fitz  # PyMuPDF
    import pytesseract
    from PIL import Image

    pages: list[str] = []
    try:
        with fitz.open(stream=content, filetype="pdf") as document:
            for index, page in enumerate(document):
                if index >= MAX_OCR_PAGES:
                    break
                pixmap = page.get_pixmap(dpi=200)
                image = Image.frombytes(
                    "RGB", (pixmap.width, pixmap.height), pixmap.samples
                )
                pages.append(pytesseract.image_to_string(image, lang=_OCR_LANG))
    except Exception as exc:
        raise ValueError("扫描件识别失败") from exc
    return "\n".join(pages)[:MAX_OCR_CHARS]
