"""Tests for optional OCR support (images and scanned PDFs).

The real ``tesseract`` binary is not installed in this environment, so every
test mocks OCR; nothing here shells out to tesseract.
"""

from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

from app.resume_parser import extract, ocr
from app.resume_parser.extract import (
    MAX_UPLOAD_BYTES,
    ResumeFileTooLarge,
    ResumeTextExtractionError,
    UnsupportedResumeFile,
    extract_resume_text,
)
from app.resume_parser.ocr import (
    MAX_OCR_CHARS,
    OcrUnavailable,
    ocr_available,
    ocr_image_bytes,
)


def _empty_pdf_bytes() -> bytes:
    """Build a minimal, valid one-page PDF with no extractable text."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length 0 >>\nstream\n\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(obj + b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def _png_bytes() -> bytes:
    output = BytesIO()
    Image.new("RGB", (2, 2), "white").save(output, format="PNG")
    return output.getvalue()


def test_image_file_uses_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extract, "ocr_image_bytes", lambda content: "OCR IMAGE TEXT")

    assert extract_resume_text("resume.png", b"fake image bytes") == "OCR IMAGE TEXT"


@pytest.mark.parametrize("filename", ["resume.png", "resume.JPG", "resume.jpeg", "resume.webp"])
def test_all_image_extensions_route_to_ocr(
    monkeypatch: pytest.MonkeyPatch, filename: str
) -> None:
    monkeypatch.setattr(extract, "ocr_image_bytes", lambda content: "OCR IMAGE TEXT")

    assert extract_resume_text(filename, b"fake") == "OCR IMAGE TEXT"


def test_scanned_pdf_uses_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extract, "ocr_pdf_bytes", lambda content: "OCR SCANNED TEXT")

    assert extract_resume_text("scan.pdf", _empty_pdf_bytes()) == "OCR SCANNED TEXT"


def test_image_ocr_unavailable_raises_fixed_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "ocr_available", lambda: False)

    with pytest.raises(ResumeTextExtractionError) as excinfo:
        extract_resume_text("resume.png", b"fake")

    assert str(excinfo.value) == "该文件需要 OCR 才能提取文本；当前环境未启用 OCR"


def test_scanned_pdf_ocr_unavailable_raises_fixed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ocr, "ocr_available", lambda: False)

    with pytest.raises(ResumeTextExtractionError) as excinfo:
        extract_resume_text("scan.pdf", _empty_pdf_bytes())

    assert str(excinfo.value) == "PDF 中没有可提取文本，可能是扫描件；当前环境未启用 OCR"


def test_image_ocr_parse_failure_raises_safe_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(content: bytes) -> str:
        raise ValueError("bad image")

    monkeypatch.setattr(extract, "ocr_image_bytes", boom)

    with pytest.raises(ResumeTextExtractionError) as excinfo:
        extract_resume_text("resume.png", b"fake")

    assert str(excinfo.value) == "图片识别失败，请上传清晰图片"
    assert "bad image" not in str(excinfo.value)


def test_scanned_pdf_ocr_parse_failure_raises_safe_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(content: bytes) -> str:
        raise ValueError("bad pdf")

    monkeypatch.setattr(extract, "ocr_pdf_bytes", boom)

    with pytest.raises(ResumeTextExtractionError) as excinfo:
        extract_resume_text("scan.pdf", _empty_pdf_bytes())

    assert str(excinfo.value) == "扫描件识别失败，请上传清晰文件"
    assert "bad pdf" not in str(excinfo.value)


def test_oversized_image_is_rejected() -> None:
    with pytest.raises(ResumeFileTooLarge):
        extract_resume_text("resume.png", b"x" * (MAX_UPLOAD_BYTES + 1))


def test_unsupported_extension_message_mentions_images() -> None:
    with pytest.raises(UnsupportedResumeFile) as excinfo:
        extract_resume_text("resume.rtf", b"text")

    assert str(excinfo.value) == "仅支持 PDF、DOCX、Markdown、TXT 和图片文件"


def test_ocr_available_requires_tesseract_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert ocr_available() is False

    monkeypatch.setattr("shutil.which", lambda name: "C:/fake/tesseract")
    assert ocr_available() is True


def test_ocr_image_truncates_to_max_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    import pytesseract

    monkeypatch.setattr("shutil.which", lambda name: "C:/fake/tesseract")
    monkeypatch.setattr(
        pytesseract, "image_to_string", lambda image, lang=None: "x" * (MAX_OCR_CHARS + 100)
    )

    assert len(ocr_image_bytes(_png_bytes())) == MAX_OCR_CHARS


def test_ocr_image_unavailable_without_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: None)

    with pytest.raises(OcrUnavailable):
        ocr_image_bytes(_png_bytes())
