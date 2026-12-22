from __future__ import annotations

from io import BytesIO

import pytest
from docx import Document
from docx.table import _Cell
from docx.text.paragraph import Paragraph

from app.resume_parser.extract import (
    MAX_EXTRACTED_CHARS,
    ResumeExtractedTextTooLarge,
    ResumeTextExtractionError,
    UnsupportedResumeFile,
    extract_resume_text,
)


def _docx_bytes() -> bytes:
    document = Document()
    document.add_paragraph("Jane Doe")
    document.add_paragraph("Senior engineer")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Python"
    table.cell(0, 1).text = "English"
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def _pdf_bytes(text: str = "") -> bytes:
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET" if text else ""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(stream.encode('ascii'))} >>\nstream\n{stream}\nendstream".encode(
            "ascii"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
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


def test_extracts_utf8_text_and_strips_bom() -> None:
    assert extract_resume_text("resume.TXT", b"\xef\xbb\xbfJane Doe\nEngineer") == (
        "Jane Doe\nEngineer"
    )


def test_extracts_gb18030_text_when_utf8_fails() -> None:
    assert extract_resume_text("resume.md", "张三\n工程师".encode("gb18030")) == (
        "张三\n工程师"
    )


def test_extracts_docx_paragraphs_and_table_cells() -> None:
    text = extract_resume_text("resume.docx", _docx_bytes())
    assert "Jane Doe" in text
    assert "Senior engineer" in text
    assert "Python" in text
    assert "English" in text


def test_extracts_docx_paragraphs_and_tables_in_source_order() -> None:
    document = Document()
    document.add_paragraph("Experience")
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Senior engineer at Example Corp"
    document.add_paragraph("Education")
    output = BytesIO()
    document.save(output)

    assert extract_resume_text("resume.docx", output.getvalue()) == (
        "Experience\nSenior engineer at Example Corp\nEducation"
    )


def test_extracts_pdf_text() -> None:
    text = "Jane Doe - Senior Software Engineer with Python"
    assert "Jane Doe" in extract_resume_text("resume.pdf", _pdf_bytes(text))


def test_docx_allows_max_length_paragraph_with_empty_and_trailing_chunks() -> None:
    document = Document()
    document.add_paragraph("x" * MAX_EXTRACTED_CHARS)
    document.add_paragraph("")
    document.add_paragraph(" \t")
    output = BytesIO()
    document.save(output)

    assert extract_resume_text("resume.docx", output.getvalue()) == "x" * MAX_EXTRACTED_CHARS


def test_docx_strips_leading_and_trailing_whitespace_chunks_before_bounding() -> None:
    document = Document()
    document.add_paragraph(" \n\t")
    document.add_paragraph("Jane Doe")
    document.add_paragraph("\n  ")
    output = BytesIO()
    document.save(output)

    assert extract_resume_text("resume.docx", output.getvalue()) == "Jane Doe"


def test_docx_stops_reading_paragraphs_after_exceeding_budget(monkeypatch) -> None:
    document = Document()
    document.add_paragraph("x" * (MAX_EXTRACTED_CHARS + 1))
    document.add_paragraph("must not be read")
    output = BytesIO()
    document.save(output)

    original_text = Paragraph.text
    paragraphs_read = 0

    def tracked_text(paragraph: Paragraph) -> str:
        nonlocal paragraphs_read
        paragraphs_read += 1
        return original_text.fget(paragraph)

    monkeypatch.setattr(Paragraph, "text", property(tracked_text))

    with pytest.raises(ResumeExtractedTextTooLarge, match="80,000"):
        extract_resume_text("expanded.docx", output.getvalue())

    assert paragraphs_read == 1


def test_docx_stops_reading_table_cells_after_exceeding_budget(monkeypatch) -> None:
    document = Document()
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "x" * (MAX_EXTRACTED_CHARS + 1)
    table.cell(0, 1).text = "must not be read"
    output = BytesIO()
    document.save(output)

    original_text = _Cell.text
    cells_read = 0

    def tracked_text(cell: _Cell) -> str:
        nonlocal cells_read
        cells_read += 1
        return original_text.fget(cell)

    monkeypatch.setattr(_Cell, "text", property(tracked_text))

    with pytest.raises(ResumeExtractedTextTooLarge, match="80,000"):
        extract_resume_text("expanded.docx", output.getvalue())

    assert cells_read == 1


def test_pdf_stops_reading_pages_after_exceeding_budget(monkeypatch) -> None:
    import pdfplumber

    class Page:
        def __init__(self, text: str) -> None:
            self.text = text
            self.read = False

        def extract_text(self) -> str:
            self.read = True
            return self.text

    pages = [Page("x" * 40_001), Page("y" * 40_001), Page("must not be read")]

    class Pdf:
        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        @property
        def pages(self):
            return pages

    monkeypatch.setattr(pdfplumber, "open", lambda _source: Pdf())

    with pytest.raises(ResumeExtractedTextTooLarge, match="80,000"):
        extract_resume_text("expanded.pdf", _pdf_bytes("in-memory fixture"))

    assert [page.read for page in pages] == [True, True, False]


def test_pdf_discards_oversized_trailing_whitespace_with_bounded_pending_state(
    monkeypatch,
) -> None:
    import pdfplumber
    from app.resume_parser import extract

    class Page:
        def __init__(self, text: str) -> None:
            self.text = text

        def extract_text(self) -> str:
            return self.text

    long_text = "Jane Doe - Senior Software Engineer with Python experience"

    class Pdf:
        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        pages = [Page(long_text), Page(" " * (MAX_EXTRACTED_CHARS * 4))]

    original_add = extract._BoundedTextAccumulator.add
    pending_lengths: list[int] = []

    def tracked_add(accumulator, text: str) -> None:
        original_add(accumulator, text)
        pending_lengths.append(len(accumulator._pending_whitespace))

    monkeypatch.setattr(pdfplumber, "open", lambda _source: Pdf())
    monkeypatch.setattr(extract._BoundedTextAccumulator, "add", tracked_add)

    assert extract_resume_text("resume.pdf", _pdf_bytes("in-memory fixture")) == long_text
    assert pending_lengths
    assert max(pending_lengths) <= MAX_EXTRACTED_CHARS


def test_pdf_raises_when_oversized_pending_whitespace_becomes_internal(
    monkeypatch,
) -> None:
    import pdfplumber

    class Page:
        def __init__(self, text: str) -> None:
            self.text = text
            self.read = False

        def extract_text(self) -> str:
            self.read = True
            return self.text

    pages = [
        Page("Jane Doe"),
        Page(" " * (MAX_EXTRACTED_CHARS * 2)),
        Page("Engineer"),
        Page("must not be read"),
    ]

    class Pdf:
        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        @property
        def pages(self):
            return pages

    monkeypatch.setattr(pdfplumber, "open", lambda _source: Pdf())

    with pytest.raises(ResumeExtractedTextTooLarge, match="80,000"):
        extract_resume_text("expanded.pdf", _pdf_bytes("in-memory fixture"))

    assert [page.read for page in pages] == [True, True, True, False]


def test_empty_or_scanned_pdf_raises_without_ocr() -> None:
    with pytest.raises(ResumeTextExtractionError, match="扫描"):
        extract_resume_text("scan.pdf", _pdf_bytes())


@pytest.mark.parametrize(
    ("filename", "content"),
    [("broken.pdf", b"not a pdf"), ("broken.docx", b"not a docx")],
)
def test_corrupt_documents_raise_safe_extraction_error(filename: str, content: bytes) -> None:
    with pytest.raises(ResumeTextExtractionError):
        extract_resume_text(filename, content)


def test_unsupported_extension_raises_typed_error() -> None:
    with pytest.raises(UnsupportedResumeFile):
        extract_resume_text("resume.rtf", b"text")


def test_empty_text_raises_typed_error() -> None:
    with pytest.raises(ResumeTextExtractionError):
        extract_resume_text("resume.txt", b"\xef\xbb\xbf \n\t")


def test_extracted_text_limit_is_enforced() -> None:
    with pytest.raises(ResumeTextExtractionError, match="80,000"):
        extract_resume_text("resume.txt", ("x" * (MAX_EXTRACTED_CHARS + 1)).encode())
