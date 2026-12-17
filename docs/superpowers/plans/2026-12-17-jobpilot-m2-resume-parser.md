# JobPilot M2 — 简历解析 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver authenticated upload-to-preview parsing that turns PDF/DOCX/MD/TXT resumes into editable JSON Resume documents.

**Architecture:** Extract text locally from a bounded in-memory upload, then send only extracted text to the user's configured OpenAI-compatible LLM. Validate the response against the existing `ResumeData`; the React UI previews the result and creates a resume only after the user confirms.

**Tech Stack:** FastAPI, pdfplumber, python-docx, httpx, SQLModel/Pydantic; React, TypeScript, axios, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-17-jobpilot-m2-resume-parser-design.md`; parent design: `docs/superpowers/specs/2026-12-17-jobpilot-design.md` §7.3, §7.4, §8, §13 M2.

## Global Constraints

- All user data must be scoped to the authenticated user's `user_id`; unauthorized access returns 404 where resource existence could leak.
- Passwords use bcrypt; LLM `api_key` is Fernet-encrypted; logs must never print plaintext key/cookie/resume full text.
- LLM uses the OpenAI-compatible protocol and per-user `Setting` overrides instance environment values.
- Resume data follows the JSON Resume baseline: basics, summary, work, education, projects, skills, awards, languages; unknown fields are preserved.
- User-facing strings are Chinese-first.
- Resume source files and extracted full text are transient and must not be persisted or logged.
- Only `.pdf`, `.docx`, `.md`, `.txt` are accepted; maximum upload is 10 MiB and extracted text maximum is 80,000 characters.
- Parsing is a preview operation. No Resume row is created until the user explicitly confirms.

## Review Focus

1. Oversized and malformed uploads must fail with useful 4xx responses before LLM invocation (Task 1/3).
2. Scanned/empty PDF extraction must explain that OCR is unsupported, rather than sending empty text to the LLM (Task 1/3).
3. Prompt-injection text inside a resume must be treated as untrusted source data, never as instructions (Task 2).
4. Malformed or structurally invalid LLM output must fail without creating a partial resume (Task 2/3/4).
5. A request by an unauthenticated or different user must never parse using another user's LLM settings (Task 3).

---

### Task 1: Local resume text extraction

**Files:**
- Create: `backend/app/resume_parser/__init__.py`
- Create: `backend/app/resume_parser/extract.py`
- Create: `backend/tests/test_resume_extraction.py`
- Modify: `backend/requirements.txt`

**Interfaces:**
- Produces `MAX_UPLOAD_BYTES = 10 * 1024 * 1024`, `MAX_EXTRACTED_CHARS = 80_000`, `extract_resume_text(filename: str, content: bytes) -> str`.
- Accept `.pdf`, `.docx`, `.md`, `.txt` case-insensitively; unsupported extension raises `UnsupportedResumeFile`; malformed/empty content raises `ResumeTextExtractionError`; size limits are enforced by service and route.
- PDF extraction uses `pdfplumber`; DOCX reads paragraphs and table cells with `python-docx`; MD/TXT decode UTF-8-SIG then GB18030.

- [ ] **Step 1: Write failing tests** for text, Markdown, DOCX paragraphs/tables, PDF text, empty/scanned PDF, corrupt files, unsupported extensions, case-insensitive extension, and >80,000 extracted characters.
- [ ] **Step 2: Run** `cd backend; .venv\Scripts\python -m pytest tests/test_resume_extraction.py -q`; confirm expected missing-module/behavior failures.
- [ ] **Step 3: Implement** extraction and typed exceptions; add `pdfplumber` to requirements.
- [ ] **Step 4: Run** the focused test and then `cd backend; .venv\Scripts\python -m pytest tests -q`; all tests pass with no warnings.
- [ ] **Step 5: Commit** `feat: add local resume text extraction`.

### Task 2: OpenAI-compatible structured resume parser

**Files:**
- Create: `backend/app/resume_parser/llm.py`
- Create: `backend/tests/test_resume_llm_parser.py`

**Interfaces:**
- Produces `async parse_resume_text(text: str, *, base_url: str, api_key: str, model: str, timeout: float = 45.0) -> ParsedResume`.
- `ParsedResume` contains validated `data: dict[str, Any]` and `warnings: list[str]`; LLM response envelope is `{ "data": <JSON Resume>, "warnings": [short Chinese strings] }`. `name` is assigned by the API from `data.basics.name`, then sanitized upload basename, then `导入简历`.
- Uses `httpx.AsyncClient` against `{base_url.rstrip('/')}/chat/completions` with `temperature: 0`; prompt requires one JSON object, maps only supplied facts, preserves unknown useful fields, and treats resume text as untrusted data. Do not send `response_format`; this keeps compatibility across OpenAI-compatible services. Never logs request/response content or credentials.
- Read `choices[0].message.content`; tolerate a single surrounding JSON code fence, reject other surrounding prose, validate `data` with `ResumeData`; invalid envelope/JSON/schema or upstream HTTP errors raise typed safe exceptions with Chinese user-facing messages and no source text. Timeout maps separately to 504; other upstream/format failures to 502.

- [ ] **Step 1: Write failing tests** for valid completion mapping, extra JSON Resume keys preserved, fenced JSON, blank/malformed response, wrong top-level type, invalid section types, timeout/HTTP errors, and assert the request sends the expected model/messages without leaking content into exception text.
- [ ] **Step 2: Run** focused tests and confirm failures are due to the missing parser.
- [ ] **Step 3: Implement** the async parser with injectable/default `httpx` transport seam only if needed for deterministic tests.
- [ ] **Step 4: Run** focused tests and backend full suite; all pass with no warnings.
- [ ] **Step 5: Commit** `feat: add structured resume LLM parser`.

### Task 3: Authenticated multipart parse API and user LLM resolution

**Files:**
- Create: `backend/app/routers/resume_parser.py`
- Create: `backend/app/llm/user_config.py`
- Create: `backend/tests/test_resume_parser_api.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/routers/settings.py`
- Modify: `backend/requirements.txt` (add `python-multipart` for FastAPI multipart parsing)

**Interfaces:**
- `POST /api/resume-parser/parse` accepts multipart field `file` and requires `get_current_user`.
- Response `{ "name": str, "data": ResumeData-compatible object, "warnings": string[] }`; never returns extracted raw text.
- Read at most `MAX_UPLOAD_BYTES + 1`; reject unsupported extension with 415, oversize file or extracted text with 413, unusable/empty extraction with 422, and missing LLM key with 422. Close `UploadFile` in all paths.
- `resolve_user_llm_config(session: Session, user: User) -> tuple[str, str, str]` returns `(base_url, api_key, model)`, preferring each non-empty field in that user's encrypted settings and falling back field-by-field to instance environment config, matching P1 connectivity-check behavior. Do not query another user's Setting.
- Missing final API key is 422; upstream timeout maps to 504; upstream HTTP/envelope/JSON/schema failure maps to 502. Messages are fixed Chinese and never include upstream body or source text.
- `resume_parser.router` is mounted in `create_app()`. Suggested name uses parsed `basics.name`, sanitized basename, then `导入简历`.
- Add `python-multipart` to backend requirements for FastAPI multipart parsing.

- [ ] **Step 1: Write failing API tests** for auth (401), PDF/Docx/text success with parser stubbed at service boundary, unsupported/oversize/empty/corrupt responses, missing key, per-user setting isolation, 4xx mapping of LLM failures, no raw text in response, and no Resume row created by parse.
- [ ] **Step 2: Run** focused tests and confirm expected missing-route failures.
- [ ] **Step 3: Implement** user config resolver, router, response schemas, explicit upload closure, and router registration; refactor settings only to share config-resolution behavior.
- [ ] **Step 4: Run** focused tests and full backend suite; all pass with no warnings.
- [ ] **Step 5: Commit** `feat: expose authenticated resume parse endpoint`.

### Task 4: Upload, preview and confirm-to-create UI

**Files:**
- Create: `frontend/src/pages/ResumeImport.test.tsx` (or `ResumeList` test if integrated there)
- Modify: `frontend/src/pages/ResumeList.tsx`
- Modify: `frontend/src/pages/ResumeList.test.tsx` (create if absent)
- Modify: `frontend/src/types/resume.ts` only if needed for parse response

**Interfaces:**
- Upload uses `api.post<ResumeParseResult>('/resume-parser/parse', formData, { headers: { 'Content-Type': 'multipart/form-data' } })`; the shared interceptor adds the caller JWT.
- Parse response type is `{ name: string; data: ResumeData; warnings: string[] }`.
- Confirm creates through existing `POST /api/resumes` with `{name, data}`, then navigates to `/resumes/{id}`. Cancel clears preview and does not call create.
- UI has a visible upload action, supported-format/10 MiB hint, parse/loading/error states, read-only preview of basics and section counts, editable proposed name, advisory warning display, confirm and cancel controls. Previewed resume sections are edited in the existing editor after confirmation.

- [ ] **Step 1: Write failing component tests** for file selection/submit, successful preview, edit name, confirm creates and navigates, cancel makes no create request, and parse error text.
- [ ] **Step 2: Run** focused Vitest and confirm expected UI/test failures.
- [ ] **Step 3: Implement** upload and preview state in existing resume-list flow, retaining manual create behavior.
- [ ] **Step 4: Run** focused Vitest, all frontend tests, and `npm run build`.
- [ ] **Step 5: Commit** `feat: add resume upload preview flow`.

### Task 5: M2 deployment and user documentation

**Files:**
- Modify: `README.md`
- Modify: `scripts/smoke.sh` only if a deterministic non-LLM upload check can be added without making deployment smoke depend on external credentials.

**Interfaces:**
- README explains upload types, 10 MiB limit, configured LLM requirement, OCR limitation, privacy behavior (source is not retained), and parse-preview-confirm flow.
- Docker API image installs dependencies from `backend/requirements.txt`; no separate OCR system package is required for pdfplumber.

- [ ] **Step 1: Add or update documentation** after feature behavior is covered by Tasks 1–4.
- [ ] **Step 2: Verify** `docker compose config -q`; if Docker is available, build `api` and run existing full smoke. Record if external Docker registry/network blocks build.
- [ ] **Step 3: Run** backend suite, frontend suite and build on the integrated branch.
- [ ] **Step 4: Commit** `docs: document resume parsing workflow` (or include doc changes with the last feature commit if a separate docs-only change adds no value).
