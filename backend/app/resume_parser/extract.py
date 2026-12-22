from __future__ import annotations

from io import BytesIO
from pathlib import PurePath

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.resume_parser.ocr import (
    OcrUnavailable,
    ocr_image_bytes,
    ocr_pdf_bytes,
)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_EXTRACTED_CHARS = 80_000
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
_SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"} | _IMAGE_EXTENSIONS
_PDF_OCR_TEXT_THRESHOLD = 40


class ResumeParserError(Exception):
    """Base class for safe resume parser errors."""


class UnsupportedResumeFile(ResumeParserError):
    """Raised when a resume filename has an unsupported extension."""


class ResumeTextExtractionError(ResumeParserError):
    """Raised when a supported file cannot produce usable text."""


class ResumeFileTooLarge(ResumeTextExtractionError):
    """Raised when an upload exceeds the parser's in-memory size limit."""


class ResumeExtractedTextTooLarge(ResumeTextExtractionError):
    """Raised when extracted resume text exceeds its character limit."""


class _BoundedTextAccumulator:
    """Collect extracted chunks without retaining text beyond the parser limit."""

    def __init__(self) -> None:
        self._text = ""
        self._pending_whitespace = ""
        self._pending_whitespace_overflow = False
        self._seen_chunk = False
        self._has_content = False

    def add(self, text: str) -> None:
        separator = "\n" if self._seen_chunk else ""
        self._seen_chunk = True
        if not self._has_content:
            first_content = self._first_non_whitespace(text)
            if first_content is None:
                return
            self._has_content = True
            self._commit_content(text, first_content)
            return

        self._append_pending(separator)
        first_content = self._first_non_whitespace(text)
        if first_content is None:
            self._append_pending(text)
            return
        self._commit_content(text, first_content)

    @staticmethod
    def _first_non_whitespace(text: str) -> int | None:
        for index, character in enumerate(text):
            if not character.isspace():
                return index
        return None

    def _append_pending(self, whitespace: str, start: int = 0) -> None:
        available = MAX_EXTRACTED_CHARS - len(self._pending_whitespace)
        whitespace_length = len(whitespace) - start
        retained = min(whitespace_length, available)
        if retained:
            self._pending_whitespace += whitespace[start : start + retained]
        if retained < whitespace_length:
            self._pending_whitespace_overflow = True

    def _commit_content(self, text: str, first_content: int) -> None:
        last_content = len(text) - 1
        while text[last_content].isspace():
            last_content -= 1
        committed_length = last_content - first_content + 1
        if (
            self._pending_whitespace_overflow
            or len(self._text) + len(self._pending_whitespace) + committed_length
            > MAX_EXTRACTED_CHARS
        ):
            raise ResumeExtractedTextTooLarge("提取文本超过 80,000 字符限制")
        self._text += self._pending_whitespace + text[first_content : last_content + 1]
        self._pending_whitespace = ""
        self._pending_whitespace_overflow = False
        self._append_pending(text, last_content + 1)

    def text(self) -> str:
        return self._text


def extract_resume_text(filename: str, content: bytes) -> str:
    """Extract bounded, non-empty text from a supported resume file."""
    extension = PurePath(filename).suffix.lower()
    if extension not in _SUPPORTED_EXTENSIONS:
        raise UnsupportedResumeFile("仅支持 PDF、DOCX、Markdown、TXT 和图片文件")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ResumeFileTooLarge("上传文件超过 10 MiB 限制")

    try:
        if extension in {".md", ".txt"}:
            text = _extract_text_file(content)
        elif extension == ".docx":
            text = _extract_docx(content)
        elif extension in _IMAGE_EXTENSIONS:
            text = _extract_image(content)
        else:
            text = _extract_pdf(content)
    except ResumeParserError:
        raise
    except Exception as exc:
        raise ResumeTextExtractionError("文件损坏或无法提取文本") from exc

    text = text.strip()
    if not text:
        if extension == ".pdf":
            raise ResumeTextExtractionError("PDF 中没有可提取文本，可能是扫描件；请上传清晰文件")
        raise ResumeTextExtractionError("文件中没有可提取文本")
    if len(text) > MAX_EXTRACTED_CHARS:
        raise ResumeExtractedTextTooLarge("提取文本超过 80,000 字符限制")
    return text


def _extract_text_file(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return content.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise ResumeTextExtractionError("文本文件编码无法识别") from exc


def _extract_docx(content: bytes) -> str:
    document = Document(BytesIO(content))
    chunks = _BoundedTextAccumulator()
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            chunks.add(block.text)
        elif isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    chunks.add(cell.text)
    return chunks.text()


def _extract_image(content: bytes) -> str:
    try:
        return ocr_image_bytes(content)
    except OcrUnavailable:
        raise ResumeTextExtractionError(
            "该文件需要 OCR 才能提取文本；当前环境未启用 OCR"
        ) from None
    except Exception as exc:
        raise ResumeTextExtractionError("图片识别失败，请上传清晰图片") from exc


def _extract_pdf(content: bytes) -> str:
    import pdfplumber

    chunks = _BoundedTextAccumulator()
    with pdfplumber.open(BytesIO(content)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            if page_text:
                chunks.add(page_text)
    text = chunks.text()
    if len(text.strip()) >= _PDF_OCR_TEXT_THRESHOLD:
        return text

    # Little or no embedded text: likely a scanned PDF. Try optional OCR, but
    # never discard real (if brief) embedded text just because OCR is missing.
    try:
        ocr_text = ocr_pdf_bytes(content)
        return ocr_text or text
    except OcrUnavailable:
        if text.strip():
            return text
        raise ResumeTextExtractionError(
            "PDF 中没有可提取文本，可能是扫描件；当前环境未启用 OCR"
        ) from None
    except Exception as exc:
        if text.strip():
            return text
        raise ResumeTextExtractionError("扫描件识别失败，请上传清晰文件") from exc
