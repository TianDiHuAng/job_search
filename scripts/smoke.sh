#!/usr/bin/env bash
#
# JobPilot (P1) end-to-end smoke test.
#
# Registers a fresh user, creates a resume, then exercises the health and
# export endpoints. Downloads are checked for the right Content-Type, and the
# PDF is additionally TEXT-EXTRACTED to assert a known Chinese name ("朱文宇")
# is really present -- proving CJK fonts are installed (no "tofu" boxes). The
# resume id is read from the API response -- nothing is hardcoded. JSON is
# parsed with a small sed helper so `jq` is not required.
#
# Usage:
#   bash scripts/smoke.sh                          # defaults to http://localhost:8080
#   BASE_URL=http://localhost:8000 bash scripts/smoke.sh
#
# Requires: bash, curl, sed. PDF text extraction uses (in order) `pdftotext`,
# a running `api` docker compose service's `pdftotext`, or a `pypdf` one-liner.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
EMAIL="smoke-$(date +%s)-$$@example.com"
PASSWORD='SmokeTest123'
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "PASS: $*"; }

# Extract the first value of a JSON field (string or number) from stdin without jq.
json_field() {
  sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\{0,1\}\([^\",}[:space:]]*\)\"\{0,1\}.*/\1/p" | head -n1
}

# Assert a response Content-Type starts with the expected media type.
check_content_type() {
  local expected="$1" actual="$2" label="$3"
  case "$actual" in
    "$expected"*) pass "$label (content-type: $actual)" ;;
    *) fail "$label: expected content-type '$expected*' but got '$actual'" ;;
  esac
}

# Extract plain text from a PDF for content assertions. Tries, in order:
#   1. $PDFTOTEXT (explicit override) or a local `pdftotext`
#   2. `pdftotext` inside a running docker compose `api` service
#   3. a python `pypdf` one-liner (python3 or python)
extract_pdf_text() {
  local pdf="$1"
  if [ -n "${PDFTOTEXT:-}" ]; then
    "$PDFTOTEXT" "$pdf" -
  elif command -v pdftotext >/dev/null 2>&1; then
    pdftotext "$pdf" -
  elif docker compose ps --services --filter status=running 2>/dev/null | grep -qx 'api'; then
    docker compose exec -T api pdftotext - - < "$pdf"
  elif docker.exe compose ps --services --filter status=running 2>/dev/null | grep -qx 'api'; then
    # Windows Docker Desktop reached from WSL/Git Bash (no `docker` on PATH).
    docker.exe compose exec -T api pdftotext - - < "$pdf"
  elif python3 -c 'import pypdf' >/dev/null 2>&1; then
    python3 -c 'import sys, pypdf; r=pypdf.PdfReader(sys.argv[1]); print("\n".join((p.extract_text() or "") for p in r.pages))' "$pdf"
  elif python -c 'import pypdf' >/dev/null 2>&1; then
    python -c 'import sys, pypdf; r=pypdf.PdfReader(sys.argv[1]); print("\n".join((p.extract_text() or "") for p in r.pages))' "$pdf"
  else
    fail "no PDF text extractor available: install pdftotext/pypdf, or run against a 'docker compose' stack with the api service up"
  fi
}

echo "== JobPilot smoke test against $BASE_URL =="

# 1. Health check.
health="$(curl -fsS "$BASE_URL/api/health")" || fail "GET /api/health unreachable"
printf '%s' "$health" | grep -q '"status"[[:space:]]*:[[:space:]]*"ok"' \
  || fail "health did not return status ok: $health"
pass "GET /api/health -> $health"

# 2. Register a brand-new user (the first user on a fresh DB becomes admin).
register_body="$(printf '{"email":"%s","password":"%s"}' "$EMAIL" "$PASSWORD")"
register_resp="$(curl -fsS -X POST "$BASE_URL/api/auth/register" \
  -H 'Content-Type: application/json' -d "$register_body")" || fail "register request failed"
user_id="$(printf '%s' "$register_resp" | json_field id)"
[ -n "$user_id" ] || fail "register response missing id: $register_resp"
pass "POST /api/auth/register -> user id $user_id ($EMAIL)"

# 3. Log in to obtain a bearer token.
login_body="$(printf '{"email":"%s","password":"%s"}' "$EMAIL" "$PASSWORD")"
login_resp="$(curl -fsS -X POST "$BASE_URL/api/auth/login" \
  -H 'Content-Type: application/json' -d "$login_body")" || fail "login request failed"
token="$(printf '%s' "$login_resp" | json_field access_token)"
[ -n "$token" ] || fail "login response missing access_token: $login_resp"
pass "POST /api/auth/login -> bearer token acquired"

AUTH=(-H "Authorization: Bearer $token")

# 4. Create a resume and capture its id from the response (do NOT assume "1").
# The Chinese name is the anchor the PDF text-extraction assertion looks for.
create_body='{"name":"Smoke Resume","data":{"basics":{"name":"朱文宇","label":"QA","email":"smoke@example.com","summary":"Smoke test resume – CJK 中文 and emoji 🚀"}}}'
create_resp="$(curl -fsS -X POST "$BASE_URL/api/resumes" \
  -H 'Content-Type: application/json' "${AUTH[@]}" -d "$create_body")" || fail "create resume failed"
resume_id="$(printf '%s' "$create_resp" | json_field id)"
[ -n "$resume_id" ] || fail "create resume response missing id: $create_resp"
pass "POST /api/resumes -> resume id $resume_id"

# 5. Exports: assert each download's Content-Type.
json_ct="$(curl -fsS -o "$TMP_DIR/resume.json" -w '%{content_type}' \
  "${AUTH[@]}" "$BASE_URL/api/export/resume/$resume_id.json")" || fail "json export failed"
check_content_type "application/json" "$json_ct" "GET /api/export/resume/$resume_id.json"

docx_ct="$(curl -fsS -o "$TMP_DIR/resume.docx" -w '%{content_type}' \
  "${AUTH[@]}" "$BASE_URL/api/export/resume/$resume_id.docx")" || fail "docx export failed"
check_content_type \
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document" \
  "$docx_ct" "GET /api/export/resume/$resume_id.docx"

md_ct="$(curl -fsS -o "$TMP_DIR/resume.md" -w '%{content_type}' \
  "${AUTH[@]}" "$BASE_URL/api/export/resume/$resume_id.md")" || fail "md export failed"
check_content_type "text/markdown" "$md_ct" "GET /api/export/resume/$resume_id.md"

# PDF renders via headless Chromium inside the api image; this is the slowest
# check and the one most likely to fail if Playwright's browser is missing.
pdf_ct="$(curl -fsS -o "$TMP_DIR/resume.pdf" -w '%{content_type}' \
  "${AUTH[@]}" "$BASE_URL/api/export/resume/$resume_id.pdf")" \
  || fail "pdf export failed (is Playwright Chromium installed in the api image?)"
check_content_type "application/pdf" "$pdf_ct" "GET /api/export/resume/$resume_id.pdf"

# Assert the PDF actually contains rendered Chinese text, not tofu boxes.
pdf_text="$(extract_pdf_text "$TMP_DIR/resume.pdf")" \
  || fail "could not extract text from the exported PDF"
printf '%s' "$pdf_text" | grep -q '朱文宇' \
  || fail "PDF text is missing the expected Chinese name 朱文宇 (CJK fonts missing?)"
pass "GET /api/export/resume/$resume_id.pdf -> extracted text contains 朱文宇"

echo
echo "ALL CHECKS PASSED"
