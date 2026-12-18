from __future__ import annotations

from io import BytesIO
from pathlib import PurePath

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_EXTRACTED_CHARS = 80_000
_SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"}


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
        self._chunks: list[str] = []
        self._length = 0

    def add(self, text: str) -> None:
        separator_length = 1 if self._chunks else 0
        length = self._length + len(text) + separator_length
        if length > MAX_EXTRACTED_CHARS:
            raise ResumeExtractedTextTooLarge("提取文本超过 80,000 字符限制")
        self._chunks.append(text)
        self._length = length

    def text(self) -> str:
        return "\n".join(self._chunks)


def extract_resume_text(filename: str, content: bytes) -> str:
    """Extract bounded, non-empty text from a supported resume file."""
    extension = PurePath(filename).suffix.lower()
    if extension not in _SUPPORTED_EXTENSIONS:
        raise UnsupportedResumeFile("仅支持 PDF、DOCX、Markdown 和 TXT 文件")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ResumeFileTooLarge("上传文件超过 10 MiB 限制")

    try:
        if extension in {".md", ".txt"}:
            text = _extract_text_file(content)
        elif extension == ".docx":
            text = _extract_docx(content)
        else:
            text = _extract_pdf(content)
    except ResumeParserError:
        raise
    except Exception as exc:
        raise ResumeTextExtractionError("文件损坏或无法提取文本") from exc

    text = text.strip()
    if not text:
        if extension == ".pdf":
            raise ResumeTextExtractionError("PDF 中没有可提取文本，可能是扫描件；暂不支持 OCR")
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


def _extract_pdf(content: bytes) -> str:
    import pdfplumber

    chunks = _BoundedTextAccumulator()
    with pdfplumber.open(BytesIO(content)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            if page_text:
                chunks.add(page_text)
    return chunks.text()
