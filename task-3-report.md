# M2 Task 3 Report

## Delivered

- Added authenticated `POST /api/resume-parser/parse` accepting multipart `file` uploads. It reads no more than 10 MiB + 1 byte, explicitly closes the upload in `finally`, extracts supported resume files, and returns only `name`, validated `data`, and `warnings` without creating a `Resume` row.
- Added safe HTTP mappings: unsupported extension 415; upload or extracted text over limit 413; extraction or missing API key 422; LLM timeout 504; other LLM response/upstream failures 502. Responses use fixed Chinese messages.
- Added `resolve_user_llm_config(session, user)` with field-by-field decryption, authenticated-user-only lookup, and instance environment fallback. The settings connectivity check now shares this resolver.
- Registered the router, declared `python-multipart`, and added an extraction-size-specific exception so the API can distinguish 413 from other extraction failures.
- Added route, error mapping, response privacy, user isolation/config fallback, upload closure, and no-persistence tests.

## Verification

- TDD red observed before implementation: the endpoint returned 404 and resolver/route imports were missing.
- Focused: `python -m pytest tests/test_resume_parser_api.py -q` — 19 passed.
- Full backend: `python -m pytest tests -q` — 103 passed.
- Added and observed a failing precedence case for unsupported oversized files, then fixed it to return 415 before reading file content.
- `git diff --check` — clean before final staging.
- Tests used `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe`. Installed `python-multipart` into that venv because multipart support was not present in its preexisting environment.

## Review Fix Evidence

- Reproduced the cross-platform filename bug first: with POSIX path semantics forced, the new regression cases failed for both `C:\\fakepath\\Lin_Resume.txt` and `/tmp/Lin_Resume.txt` (3 focused failures including the API case).
- Updated suggested-name fallback to split client filenames on both slash conventions before stripping the extension with `PurePosixPath`, preserving the existing parsed-name and `导入简历` fallbacks.
- Focused after fix: `python -m pytest tests/test_resume_parser_api.py -q` — 22 passed.
- Full backend after fix: `python -m pytest tests -q` — 106 passed.
- Review fix commit: `fix: sanitize uploaded resume names cross-platform`.

## Commit

`feat: expose authenticated resume parse endpoint`
