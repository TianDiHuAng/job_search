#!/usr/bin/env bash
#
# JobPilot (P1) end-to-end smoke test.
#
# Registers a fresh user, creates a resume, then exercises the health and
# export endpoints, asserting the Content-Type of each download. The resume id
# is read from the API response -- nothing is hardcoded. JSON is parsed with a
# small sed helper so `jq` is not required.
#
# Usage:
#   bash scripts/smoke.sh                          # defaults to http://localhost:8080
#   BASE_URL=http://localhost:8000 bash scripts/smoke.sh
#
# Requires: bash, curl, sed.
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
create_body='{"name":"Smoke Resume","data":{"basics":{"name":"Smoke Test","label":"QA","email":"smoke@example.com","summary":"Smoke test resume – CJK 中文 and emoji 🚀"}}}'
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

echo
echo "ALL CHECKS PASSED"
