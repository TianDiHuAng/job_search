# JobPilot

Self-hostable job-seeking workbench: crawl job posts, match them against your
resume, tailor materials, and track applications.

This repository is built milestone by milestone. **P1 — Foundation + Resume
Studio** ships: register/login, per-user LLM config, a structured resume editor
with live preview, two templates, and PDF/DOCX/MD/JSON export.

## Quickstart (Docker Compose)

```bash
# 1. Create your environment file and set a real SERVER_SECRET.
cp .env.example .env
#    e.g. python -c "import secrets; print(secrets.token_urlsafe(48))"

# 2. Build and start the web + api services.
docker compose up -d --build

# 3. Open the app, then register the first account (it becomes the admin).
#    → http://localhost:8080
```

After registering, open **Settings → LLM**, enter your `LLM_BASE_URL` /
`LLM_API_KEY` / `LLM_MODEL` and save. The key is stored masked and a self-check
verifies the endpoint.

To follow startup / health status:

```bash
docker compose ps
docker compose logs -f api
```

### Resume import and parsing (M2)

在 **简历列表 → 上传简历解析** 中可以导入已有简历。服务端支持以下文件类型（扩展名不区分大小写）：

- PDF
- DOCX
- Markdown (`.md`)
- plain text (`.txt`)

单个文件最大为 **10 MiB**，提取后的文本最多 80,000 个字符。解析在请求期间完成：服务端先在本地提取文本，再将提取出的文本发送到当前用户配置的 OpenAI-compatible LLM，转换为 JSON Resume 数据。上传源文件和提取出的全文不会写入数据库、运行目录或日志，也不会在解析响应中返回。

在使用上传解析前，请在 **Settings → LLM** 配置可用的 `LLM_BASE_URL`、`LLM_API_KEY` 和 `LLM_MODEL`。用户设置中的非空字段优先；未填写的字段会逐项回退到实例环境变量（`.env` 中的 `LLM_*`）。最终没有 API key 时，解析会提示配置错误。

解析流程是 **上传 → 解析 → 预览 → 确认创建**：

1. 选择文件并开始解析。
2. 检查只读的识别结果预览和模型提示；建议简历名可以编辑。
3. 点击“确认创建”后，才会调用现有简历创建接口并进入编辑器继续校对。
4. 点击“取消”会清除预览，不会创建简历。

扫描版或图片型 PDF **不支持 OCR**。如果 PDF 没有可复制的文本，解析会提示可能是扫描件；请改用可复制文本的 PDF、DOCX、Markdown 或 TXT。文件损坏、空文件或无法提取文本也会在调用 LLM 前拒绝。

常见错误会返回明确的 HTTP 状态，且不会包含上游响应正文或简历原文：

| 状态 | 情况 |
| ----- | ----- |
| `401` | 未登录 |
| `415` | 文件类型不受支持 |
| `413` | 文件超过 10 MiB，或提取文本超过上限 |
| `422` | 文件无法提取文本、扫描 PDF（无 OCR），或未配置可用的 LLM key |
| `502` | LLM 上游错误、返回格式错误或不是有效 JSON Resume |
| `504` | LLM 请求超时 |

API 镜像直接从 `backend/requirements.txt` 安装 `pdfplumber` 和 `python-multipart`；`pdfplumber` 不需要额外的 OCR 系统包。

### What runs

| Service | Image | Host port | Purpose |
| -------- | ----- | --------- | ------- |
| `web`    | `Dockerfile.web` (nginx) | `8080` | Serves the built SPA and reverse-proxies `/api` → `api:8000` |
| `api`    | `Dockerfile.api` (uvicorn) | `8000` | FastAPI app with headless Chromium for PDF export |

Runtime data (the SQLite database and, when `SERVER_SECRET` is unset, the
auto-generated `.server_secret`) is persisted to `./data` on the host via the
`./data:/app/data` bind mount, so rebuilding the containers never loses data.

The `api` container runs as a non-root user (`uid 10001`) and `web` as the
unprivileged nginx user. On a Linux host, make the bind-mounted data directory
writable by that uid once (`sudo chown -R 10001:10001 data`) so SQLite can
create its database.

The `api` container reports healthy once `GET /api/health` returns `ok`; `web`
starts only after that.

### Optional: Postgres

A Postgres 16 service is defined in `docker-compose.yml` behind the `postgres`
profile, but it is **not** started by default (the backend defaults to SQLite):

```bash
docker compose --profile postgres up -d
```

Using it requires adding a Postgres driver to `backend/requirements.txt`
(`psycopg[binary]`) and setting `DATABASE_URL` accordingly — see the comments in
`docker-compose.yml` and `.env.example`.

## Smoke test

`scripts/smoke.sh` drives the running stack end-to-end: it registers a fresh
user, creates a resume (with a known Chinese name, `朱文宇`), checks
`/api/health`, and downloads the JSON, DOCX, Markdown and PDF exports, asserting
each response `Content-Type`. The PDF is additionally text-extracted (via
`pdftotext` in the api container or a `pypdf` fallback) to assert the Chinese
name is really present — catching missing CJK fonts. It needs only `bash`,
`curl` and `sed` (no `jq`).

```bash
bash scripts/smoke.sh                          # against http://localhost:8080
BASE_URL=http://localhost:8000 bash scripts/smoke.sh   # against the api directly
```

## Local development (without Docker)

Backend (Python 3.11):

```bash
cd backend
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

Frontend (Node 20+):

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173, proxies /api to :8000
```

Set `SERVER_SECRET` (and optionally `DATABASE_URL`) in your shell or a `backend/.env`.
For PDF export locally, install Chromium once: `python -m playwright install chromium`.

## Project layout

```
backend/            FastAPI app, migrations, tests (app/, migrations/, tests/)
frontend/           React + Vite SPA (src/)
scripts/smoke.sh    End-to-end smoke test
Dockerfile.api      API image (uvicorn + Playwright Chromium)
Dockerfile.web      Web image (Vite build → nginx)
docker-compose.yml  web + api (+ optional postgres profile)
.env.example        Environment template (copy to .env)
```
