# JobPilot M3 爬取框架与 Boss 适配器设计

> 状态：实现前设计
> 日期：2026-12-19
> 基线：M2 `c2f810f`

## 1. 意图

M3 把 JobPilot 从“简历工作台”推进到“岗位池”：用户可以保存站点会话，按关键词、城市、页数等参数启动一次爬取，看到实时进度，暂停后续跑，并把岗位按用户隔离地去重入库。首个站点是 Boss直聘；后续猎聘和实习僧只需要实现同一适配器协议。

## 2. 目标

- 定义不依赖具体招聘站的 `SiteAdapter` 接口和统一的岗位规范化模型。
- 记录 `SiteSession`、`CrawlTask`、`CrawlTaskEvent`、`Job`、`JobPreference`，所有用户数据以 `user_id` 隔离。
- 提供任务创建、列表、详情、暂停、恢复、取消和 SSE 事件接口。
- 独立 worker 进程在有界并发下执行搜索、分页、详情解析、checkpoint 和去重；中断后从 checkpoint 恢复。
- 提供 `browser` 服务的会话 provider 边界：有头 Chromium 运行在 Xvfb 下，用户登录会话按用户/站点持久化并隔离；M3 实现登录/就绪状态和会话获取协议，不绕过验证码。
- 提供 Boss 适配器：使用已有登录浏览器上下文，解析搜索结果和详情页，保留来源 URL/站点 ID，并对字段缺失安全降级。
- 前端提供最小岗位池：填写搜索参数、启动/暂停/恢复任务、显示进度和已入库岗位。
- 通过本地 HTML 和假浏览器测试所有核心逻辑；部署仍可在没有外部招聘站的情况下启动。

## 3. 非目标与反目标

- M3 不做匹配评分、材料生成、半自动投递或站点验证码绕过；这些分别属于 M4–M6。
- 不在 API 进程里直接执行不可控的长时间 Playwright 工作；任务由独立 worker 通过 DB 任务表领取，浏览器由独立 browser 服务提供。
- 不伪造 UA、指纹或绕过登录/验证码。登录由人在环浏览器完成，适配器只复用已授权会话。
- 不跨用户共享岗位、cookie 或浏览器画面；会话凭据不进入日志、响应或 Git。
- 不在自动化验收中访问真实招聘站；真实站点的选择器变化通过适配器测试和运行时事件暴露。

## 4. 约束

- 后端继续使用 FastAPI + SQLModel + SQLite，沿用当前启动时建表机制。
- 浏览器能力通过 `BrowserSessionProvider`/`BrowserContext` 最小协议注入，生产实现使用有头 Chromium/Playwright，测试实现为内存假页面。
- 长任务必须有状态机、单用户归属检查、事件序号和 checkpoint；重复请求不能创建第二个同用户/站点运行中的任务。
- 页面抽取只接受站点页面数据，不执行页面中的文本指令；外部文本是不可信数据。

## 5. 方案比较与选择

### 方案 A：路由直接调用 Playwright

实现快，但 HTTP 请求生命周期会绑定浏览器，暂停/断点/崩溃恢复困难，也难以测试。淘汰。

### 方案 B：统一适配器 + 可注入浏览器 + 独立 worker（采用）

路由只写任务和调度，适配器只负责站点交互，独立 worker 负责状态和 checkpoint，browser 服务负责有头 Chromium 会话。API 与 worker 通过 SQLite/Postgres 任务表协作，不引入 Redis。核心逻辑可以用假页面测试，生产 provider 通过 browser 服务复用持久化上下文。

### 方案 C：直接依赖第三方爬取框架

能减少部分浏览器代码，但会引入站点生命周期、登录态和任务状态的二次抽象，难以保证多用户隔离和可暂停语义。M3 先保留自己的窄接口，必要时以后在 provider 内接入。

## 6. 数据模型

### `SiteSession`

`id`, `user_id`, `site`, `status` (`needs_login|ready|expired|error`), `storage_ref`（加密/opaque 引用，不是 cookie 响应字段）, `last_error`, `created_at`, `updated_at`。唯一约束为 `(user_id, site)`。browser provider 只接受当前用户和站点的引用，不能跨用户打开 profile。

### `JobPreference`

`id`, `user_id`, `target_roles`, `cities`, `salary_min`, `salary_max`, `job_type`, `experience_level`, `degree`, `remote_ok`, `updated_at`。唯一约束为 `user_id`。M3 API 支持保存，后续匹配和搜索参数推断复用。

### `Job`

`id`, `user_id`, `site`, `external_id`, `url`, `title`, `company`, `company_info`, `city`, `salary_text`, `salary_min`, `salary_max`, `salary_unit`, `experience_text`, `exp_level`, `degree_text`, `degree_level`, `tags`, `jd`, `raw`, `source`, `dedupe_hash`, `crawled_at`, `created_at`, `updated_at`。唯一键为 `(user_id, site, external_id)`，并用 `dedupe_hash` 处理站点临时 ID；`raw` 只保存结构化字段，不保存页面 HTML 或 cookie。

### `CrawlTask`

`id`, `user_id`, `site`, `status` (`queued|running|paused|completed|failed|cancelled`), `params`, `checkpoint`, `progress`, `stats`, `worker_id`, `lease_until`, `error_code`, `error_message`, `started_at`, `finished_at`, `created_at`, `updated_at`。`params`、`checkpoint`、`progress`、`stats` 是 JSON；错误字段只存固定安全消息。数据库约束/claim lease 保证同一用户/站点最多一个 active task。

### `CrawlTaskEvent`

`id`, `task_id`, `sequence`, `kind`, `message`, `payload`, `created_at`。`sequence` 在任务内递增，SSE 以 `id:` 输出，客户端断线可用 `Last-Event-ID` 继续。

## 7. 适配器协议

```python
class SiteAdapter(Protocol):
    site_id: str
    display_name: str
    async def check_login(self, ctx: BrowserContext) -> LoginState: ...
    async def begin_login(self, ctx: BrowserContext) -> LoginFlow: ...
    async def search(self, ctx: BrowserContext, params: CrawlParams, checkpoint: Checkpoint) -> SearchPage: ...
    async def fetch_detail(self, ctx: BrowserContext, card: JobCard) -> JobDetail: ...
    def normalize(self, card: JobCard, detail: JobDetail) -> JobRecord: ...
```

`SearchPage` 返回规范化摘要、下一页 checkpoint 和是否结束；`JobRecord` 返回统一字段和站点原始结构化字段。适配器不得写数据库，worker 统一负责 upsert、事件和 checkpoint。provider 负责把 `(user_id, site, storage_ref)` 解析成隔离的有头 `BrowserContext`；adapter 的登录钩子只驱动人在环流程，不接触其他用户的会话。

Boss v1 适配器使用已登录的浏览器页面：通过可配置的搜索 URL/选择器读取列表，按详情链接进入详情页，提取职位、公司、地点、薪资、经验、学历、描述和要求。选择器失败时返回固定 adapter error 并让任务暂停/失败，不把页面原文放入错误消息。

## 8. 任务状态与 API

- `POST /api/site-sessions/{site}/login`：创建/更新人在环登录流程并返回 opaque flow id；不接收 cookie 原文。
- `GET /api/site-sessions/{site}/login/{flow_id}`：读取当前用户登录流程状态；成功后由 provider 写入加密 storage_ref。
- `GET /api/site-sessions`：当前用户的会话状态。
- `GET/PUT /api/preferences`：读写当前用户的求职偏好。
- `POST /api/crawl-tasks`：验证站点、参数和 ready 会话后创建任务。
- `GET /api/crawl-tasks`、`GET /api/crawl-tasks/{id}`：只返回当前用户任务。
- `POST /api/crawl-tasks/{id}/pause|resume|cancel`：只允许合法状态转换。
- `GET /api/crawl-tasks/{id}/events`：SSE，支持 `Last-Event-ID`，结束时发送终态事件。浏览器端用带 Authorization 的 `fetch` 流式读取 SSE，不把 JWT 放入 URL；也可使用一次性短期 stream token。
- `GET /api/jobs`、`GET /api/jobs/{id}`：用户隔离的分页岗位池，支持 site/title/company/location 过滤。

所有端点使用现有 bearer auth。不存在的资源统一 404；他人资源不能通过 ID 探测到状态细节。

## 9. worker 与断点

任务启动时写入 `queued`，worker 通过数据库 claim/lease 原子地转为 `running`。每页完成时在同一数据库事务内 upsert 岗位、写 checkpoint、计数和事件，避免 checkpoint 超过已提交岗位。暂停/取消通过数据库状态检查；在下一页边界停止，不中断正在解析的单个详情。worker 心跳续租，过期的 `running` 任务由恢复扫描重新排队；`paused` 保持暂停。数据库约束/claim lease 保证单个用户/站点只允许一个 active 任务。

## 10. 前端

岗位池页面包含搜索参数表单、会话状态提示、任务进度条、暂停/恢复按钮、错误提示和岗位列表。任务通过带 bearer 的 fetch-SSE 消费进度并在连接失败时轮询回退；页面不展示 raw 页面内容或会话凭据。

## 11. 验收

- 单元测试覆盖模型约束、适配器字段解析、重复岗位 upsert、状态转换、暂停/恢复/取消、checkpoint 恢复、事件 Last-Event-ID 和用户隔离。
- API 测试覆盖认证、未登录、跨用户 ID、会话未就绪、任务生命周期、岗位筛选和 SSE。
- 前端测试覆盖创建/暂停/恢复/完成任务和岗位列表渲染。
- 独立验收：全后端、全前端、生产构建、Compose 配置/API 镜像构建和无外部站点的 smoke 均通过。

## 12. 留给实现者的决定

- 具体 Boss 选择器、搜索 URL、事件消息文案和前端布局由实现者按上述边界决定。
- 生产 browser provider 使用有头 Chromium + Xvfb，并为每个用户/站点维护独立持久化 profile；M3 必须提供 compose 中的 browser 与 worker 服务、登录流程状态和会话隔离边界。具体 noVNC UI 细节可在部署打磨阶段完善，但不能用 headless 抓取替代。
