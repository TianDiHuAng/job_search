# Task 1: bounded resume extraction

## Change

- Added a bounded accumulator that counts chunk text and join separators before retaining each chunk.
- DOCX paragraph/table-cell and PDF page extraction now raise `ResumeExtractedTextTooLarge` immediately when the accumulated text exceeds 80,000 characters. The existing public message remains `提取文本超过 80,000 字符限制`.
- Added in-memory DOCX fixtures that verify later paragraphs and table cells are not read after overflow, and an in-memory PDF page fixture that verifies extraction stops before the next page.

## Verification

- TDD red: `python -X utf8 -m pytest tests/test_resume_extraction.py -q` showed the three new stop-reading assertions fail against the old implementation (it read the second paragraph, second table cell, and third PDF page).
- Focused green: `python -X utf8 -m pytest tests/test_resume_extraction.py -q` — **14 passed** (3 existing pytest/Starlette configuration/deprecation warnings).
- Full backend suite attempted. The runner initially lacked declared `pdfplumber` and `email-validator`; after adding them to the local Python environment, the full suite did not complete within the 10-minute command limit. Observed environment/baseline failures included missing `alembic`, a UTC serialization assertion expecting a trailing `Z`, and Windows `ValueError: the environment variable is longer than 32767 characters`. The parser API subset also exceeded its 2-minute limit. Full-suite status is therefore **incomplete**, not passing.
- `git diff --check` — clean.
