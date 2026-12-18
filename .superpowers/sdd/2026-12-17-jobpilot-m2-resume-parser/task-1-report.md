# Task 1 Report — Local Resume Text Extraction

## Status

Completed Task 1 for the M2 resume parser in worktree `jobpilot-m2`.

## Commit

- `85b78a4 feat: add local resume text extraction`

## Implementation

Created:

- `backend/app/resume_parser/__init__.py`
- `backend/app/resume_parser/extract.py`
- `backend/tests/test_resume_extraction.py`

Modified:

- `backend/requirements.txt` — added `pdfplumber`

The extractor provides:

- `MAX_UPLOAD_BYTES = 10 * 1024 * 1024`
- `MAX_EXTRACTED_CHARS = 80_000`
- `extract_resume_text(filename: str, content: bytes) -> str`
- Typed parser errors: `ResumeParserError`, `UnsupportedResumeFile`, `ResumeTextExtractionError`, and `ResumeFileTooLarge`
- Case-insensitive `.pdf`, `.docx`, `.md`, and `.txt` extension handling
- UTF-8 with BOM (`utf-8-sig`) followed by GB18030 fallback for Markdown/TXT
- DOCX paragraph and table-cell extraction through `python-docx`
- PDF text extraction through `pdfplumber`
- Safe errors for unsupported, empty, corrupt, oversized, and overlong inputs
- Explicit scanned/empty PDF messaging explaining that OCR is unsupported
- Error messages do not include uploaded raw text

## TDD Evidence

1. Wrote `test_resume_extraction.py` before production parser code.
2. Ran the focused tests and observed the expected red failure during collection:
   `ModuleNotFoundError: No module named 'app.resume_parser'`.
3. Implemented the parser and added the declared PDF dependency.
4. Ran the focused suite successfully.
5. Ran the complete backend suite successfully.

## Verification

All commands used the required interpreter:

`E:\\ai_project\\something\\jobpilot\\backend\\.venv\\Scripts\\python.exe`

- Focused: `python -m pytest tests/test_resume_extraction.py -q` → **10 passed**
- Full backend: `python -m pytest tests -q` → **70 passed**
- Final focused rerun after the last source adjustment → **10 passed**
- Final full backend rerun after the last source adjustment → **70 passed**
- `git diff --cached --check` → clean
- Test output contained no warnings

`pdfplumber` was installed into the mandated backend virtual environment so the focused PDF tests could run; it is also recorded in `backend/requirements.txt` for reproducible environment setup.

## Concerns / Follow-up

- OCR remains intentionally unsupported for scanned PDFs, per the design.
- Task 3 should map `UnsupportedResumeFile`, `ResumeFileTooLarge`, and `ResumeTextExtractionError` to the planned HTTP status codes while enforcing route-level upload limits.
- The parser keeps source bytes and extracted text in request memory only; it does not persist or log them.

## Review Fix — Preserve DOCX Source Order

- Added a regression test with a paragraph, table, and paragraph in that order.
- TDD red: `python -m pytest tests/test_resume_extraction.py -q` → **1 failed, 10 passed**. The assertion showed `Education` appearing before the table cell text.
- Implemented block-order extraction with `Document.iter_inner_content()`, preserving paragraph/table order while keeping table-cell extraction.
- Confirmed installed `python-docx` is **1.2.0** and exposes `iter_inner_content()`.
- TDD green/focused: `python -m pytest tests/test_resume_extraction.py -q` → **11 passed in 0.29s**.
- Full backend: `python -m pytest tests -q` → **71 passed in 27.78s**.
- Commands ran from `backend` using `E:\\ai_project\\something\\jobpilot\\backend\\.venv\\Scripts\\python.exe`.

## Scoped Review Fix — Boundary Whitespace Budget

- Added regressions for a DOCX paragraph exactly `MAX_EXTRACTED_CHARS` followed by empty/trailing whitespace chunks, and for leading/trailing whitespace chunks around content.
- TDD red: `python -m pytest tests/test_resume_extraction.py -q` → **1 failed, 15 passed**; the old accumulator charged an inter-chunk separator before the empty paragraph and raised `ResumeExtractedTextTooLarge`.
- Implemented a streaming accumulator that commits only content and internal separators to the running budget while deferring whitespace removable by the final `.strip()`; overflow still raises while reading the current block/page.
- Focused green: `python -m pytest tests/test_resume_extraction.py -q` → **16 passed in 0.61s**.
- Full backend: `python -m pytest tests -q` → **111 passed in 31.31s**.
- `git diff --check` → clean.
