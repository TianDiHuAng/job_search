# M2 Task 4 Report

## Delivered

- Added the “上传简历解析” action to the resume list with supported formats (PDF, DOCX, MD, TXT) and the 10 MiB size hint.
- Added authenticated multipart parsing through the shared axios client at `/resume-parser/parse`, including parse loading feedback and server error text.
- Added a read-only preview of resume basics, summary, and section counts; parser warnings are advisory.
- Added an editable proposed name. Confirmation creates through `POST /resumes` with `{ name, data }` and navigates to `/resumes/{id}`. Cancel clears the selected file and preview without creating a resume.
- Kept the existing manual “新建简历” flow unchanged and added the `ResumeParseResult` response type.
- Added component tests for file selection and multipart submission, preview, editable name, confirm and navigation, cancel without create, and parse error display.

## TDD and Verification

- Red phase: `npm test -- src/pages/ResumeImport.test.tsx` — 4 tests failed against the missing upload UI, as expected.
- Green focused run: `npm test -- src/pages/ResumeImport.test.tsx` — 4 passed.
- Full frontend suite: `npm test` — 7 test files, 25 tests passed.
- Production build: `npm run build` — TypeScript check and Vite build passed.
- The first build caught test usage of `Array.prototype.at`, which is outside the configured TypeScript library target. Replaced it with indexed access; then reran the full suite, focused suite, and build successfully.
- `git diff --check` — clean before staging.

## Commit

`feat: add resume upload preview flow`
