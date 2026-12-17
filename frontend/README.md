# JobPilot 前端

React + TypeScript + Vite + Tailwind 单页应用。

## 本地开发

```bash
npm install
npm run dev      # http://localhost:5173
```

开发服务器通过 `vite.config.ts` 中的代理，把 `/api` 请求转发到
`http://localhost:8000`（FastAPI 后端）。后端需在 `backend` 目录单独启动：

```bash
.venv\Scripts\python -m uvicorn app.main:app --reload
```

跨域已由后端 `CORSMiddleware` 放行 `WEB_BASE_URL`（默认 `http://localhost:5173`）。

## 脚本

- `npm run build` — 类型检查 + 生产构建
- `npm test` — 运行 Vitest 单元测试
