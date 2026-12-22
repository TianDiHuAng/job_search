/**
 * JobPool page tests: job list rendering, task creation, pause/resume controls,
 * SSE completion handling and the polling fallback. The network layer (axios
 * client + global fetch) is fully mocked so no real request is issued.
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { fireEvent } from "@testing-library/react";

import JobPool from "./JobPool";

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  del: vi.fn(),
  fetch: vi.fn(),
  downloadExportData: vi.fn(),
  downloadMatchReport: vi.fn(),
}));

const appMocks = vi.hoisted(() => ({
  prepareApplication: vi.fn(),
}));

vi.mock("../api/client", () => ({
  default: { get: mocks.get, post: mocks.post, put: mocks.put, delete: mocks.del },
  getStoredToken: () => "test-token",
  downloadExportData: mocks.downloadExportData,
  downloadMatchReport: mocks.downloadMatchReport,
}));

vi.mock("../api/applications", () => ({
  prepareApplication: appMocks.prepareApplication,
}));

vi.mock("../auth/AuthContext", () => ({
  useAuth: () => ({ user: { email: "user@example.com" }, logout: vi.fn() }),
}));

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const PREFERENCE = {
  target_roles: [],
  cities: [],
  salary_min: null,
  salary_max: null,
  job_type: null,
  experience_level: null,
  degree: null,
  remote_ok: false,
  updated_at: null,
};

const TASK = {
  id: 1,
  site: "boss",
  status: "running",
  params: {},
  checkpoint: {},
  progress: { pages_completed: 0, current_page: 0 },
  stats: { jobs_saved: 0 },
  error_code: null,
  error_message: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  started_at: null,
  finished_at: null,
};

const EMPTY_PAGE = { items: [], total: 0, limit: 10, offset: 0 };

function makeJob(overrides: Record<string, unknown> = {}) {
  return {
    id: 1,
    site: "boss",
    external_id: "a1",
    url: "https://example.com/job/1",
    title: "Python Engineer",
    company: "Acme",
    company_info: null,
    city: "上海",
    salary_text: "20k-30k",
    salary_min: null,
    salary_max: null,
    salary_unit: null,
    experience_text: "3-5年",
    exp_level: null,
    degree_text: "本科",
    degree_level: null,
    tags: ["后端"],
    jd: null,
    source: null,
    crawled_at: "2026-01-01T00:00:00Z",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function pageWithJobs(items: unknown[]) {
  return { items, total: items.length, limit: 10, offset: 0 };
}

function reportFor(jobId: number, overrides: Record<string, unknown> = {}) {
  return {
    id: 100 + jobId,
    job_id: jobId,
    resume_id: 1,
    score: 60,
    verdict: "fair",
    dimensions: {},
    matched_skills: [],
    missing_skills: [],
    reasons: [],
    gaps: [],
    engine: "rules",
    model: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

/** Mirror of the backend `MaterialOut` payload, for network-mocked tests. */
function materialFor(
  jobId: number,
  kind: string,
  overrides: Record<string, unknown> = {},
) {
  return {
    id: 900 + jobId,
    job_id: jobId,
    resume_id: 1,
    kind,
    content: {},
    text: "",
    engine: "rules",
    model: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

let container: HTMLDivElement;
let root: Root;

interface ApiSetup {
  sessions?: unknown[];
  /** Per-site session lists returned when `listSiteSessions(site)` asks for a site. */
  sessionsBySite?: Record<string, unknown[]>;
  preference?: unknown;
  tasks?: unknown[];
  jobsPage?: unknown;
  taskById?: Record<number, unknown>;
  matchesPage?: unknown | (() => unknown);
  jobMatchById?: Record<number, unknown>;
}

function installApi(setup: ApiSetup = {}): void {
  mocks.get.mockImplementation(
    async (url: string, config?: { params?: Record<string, unknown> }) => {
      if (url === "/site-sessions") {
        const requestedSite =
          typeof config?.params?.site === "string" ? config.params.site : null;
        const perSite = requestedSite ? setup.sessionsBySite?.[requestedSite] : undefined;
        return {
          data:
            perSite ??
            setup.sessions ?? [
              { site: "boss", status: "ready", last_error: null, updated_at: null },
            ],
        };
      }
      if (url === "/preferences") {
        return { data: setup.preference ?? PREFERENCE };
      }
      if (url === "/crawl-tasks") {
        return { data: setup.tasks ?? [] };
      }
      if (url.startsWith("/crawl-tasks/")) {
        const id = Number(url.split("/")[2]);
        return { data: setup.taskById?.[id] ?? { ...TASK, id } };
      }
      if (url === "/jobs" || url.startsWith("/jobs?")) {
        return { data: setup.jobsPage ?? EMPTY_PAGE };
      }
      if (url === "/matches") {
        const page =
          typeof setup.matchesPage === "function"
            ? (setup.matchesPage as () => unknown)()
            : setup.matchesPage ?? { items: [], total: 0, limit: 100, offset: 0 };
        return { data: page };
      }
      if (url.startsWith("/jobs/") && url.endsWith("/match")) {
        const id = Number(url.split("/")[2]);
        const report = setup.jobMatchById?.[id];
        if (report) {
          return { data: report };
        }
        return Promise.reject({
          response: { status: 404, data: { detail: "Match report not found." } },
        });
      }
      return { data: {} };
    },
  );
}

/** Build a fake fetch Response whose body yields the given string chunks. */
function sseResponse(chunks: string[]) {
  let index = 0;
  return {
    ok: true,
    status: 200,
    body: {
      getReader() {
        return {
          async read() {
            if (index < chunks.length) {
              return { value: chunks[index++], done: false };
            }
            return { value: undefined, done: true };
          },
        };
      },
    },
  };
}

function button(text: string): HTMLButtonElement {
  const result = Array.from(container.querySelectorAll("button")).find(
    (item) => item.textContent === text,
  );
  if (!result) throw new Error(`找不到按钮：${text}`);
  return result;
}

function maybeButton(text: string): HTMLButtonElement | undefined {
  return Array.from(container.querySelectorAll("button")).find(
    (item) => item.textContent === text,
  );
}

function inputByLabel(label: string): HTMLInputElement {
  const input = container.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`);
  if (!input) throw new Error(`找不到输入框：${label}`);
  return input;
}

async function flush(times = 10): Promise<void> {
  await act(async () => {
    for (let i = 0; i < times; i += 1) {
      await Promise.resolve();
    }
  });
}

async function renderPage(initialEntry?: string): Promise<void> {
  await act(async () => {
    root.render(
      <MemoryRouter
        initialEntries={initialEntry ? [initialEntry] : undefined}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <JobPool />
        <LocationProbe />
      </MemoryRouter>,
    );
    await Promise.resolve();
  });
  await flush();
}

function LocationProbe() {
  const location = useLocation();
  return (
    <span data-testid="location">{`${location.pathname}${location.search}`}</span>
  );
}

beforeEach(() => {
  // Isolate the persisted-site preference between tests.
  try {
    localStorage.clear();
  } catch {
    // localStorage may be unavailable; the page tolerates that too.
  }
  mocks.get.mockReset();
  mocks.post.mockReset();
  mocks.put.mockReset();
  mocks.del.mockReset();
  mocks.fetch.mockReset();
  mocks.downloadExportData.mockReset();
  mocks.downloadMatchReport.mockReset();
  appMocks.prepareApplication.mockReset();
  vi.stubGlobal("fetch", mocks.fetch);
  installApi();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "clipboard");
});

test("renders the job pool list safely as text", async () => {
  installApi({
    jobsPage: {
      items: [
        {
          id: 1,
          site: "boss",
          external_id: "a1",
          url: "https://example.com/job/1",
          title: "Python Engineer",
          company: "Acme",
          company_info: null,
          city: "上海",
          salary_text: "20k-30k",
          salary_min: null,
          salary_max: null,
          salary_unit: null,
          experience_text: "3-5年",
          exp_level: null,
          degree_text: "本科",
          degree_level: null,
          tags: ["后端"],
          jd: null,
          source: null,
          crawled_at: "2026-01-01T00:00:00Z",
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
        {
          id: 2,
          site: "boss",
          external_id: "a2",
          url: "https://example.com/job/2",
          title: "Senior <img src=x onerror=alert(1)> Engineer",
          company: "Beta",
          company_info: null,
          city: "北京",
          salary_text: null,
          salary_min: null,
          salary_max: null,
          salary_unit: null,
          experience_text: null,
          exp_level: null,
          degree_text: null,
          degree_level: null,
          tags: [],
          jd: null,
          source: null,
          crawled_at: "2026-01-01T00:00:00Z",
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ],
      total: 2,
      limit: 10,
      offset: 0,
    },
  });

  await renderPage();

  expect(container.textContent).toContain("Python Engineer");
  expect(container.textContent).toContain("Acme");
  expect(container.textContent).toContain("上海");
  expect(container.textContent).toContain("20k-30k");
  expect(container.textContent).toContain("共 2 个岗位");
  // Malicious markup must be rendered as text, never as HTML.
  expect(container.querySelector("img")).toBeNull();
  expect(container.textContent).toContain("Senior <img src=x onerror=alert(1)> Engineer");
});

test("fills the search form and creates a crawl task", async () => {
  mocks.post.mockResolvedValue({ data: { ...TASK, id: 5, status: "running" } });
  installApi({ taskById: { 5: { ...TASK, id: 5, status: "running" } } });
  mocks.fetch.mockRejectedValue(new TypeError("stream unavailable"));

  await renderPage();

  act(() => {
    fireEvent.change(inputByLabel("目标职位"), { target: { value: "前端工程师,后端工程师" } });
    fireEvent.change(inputByLabel("目标城市"), { target: { value: "上海" } });
  });

  await act(async () => {
    button("开始爬取").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/crawl-tasks",
    expect.objectContaining({
      site: "boss",
      params: expect.objectContaining({
        keywords: ["前端工程师", "后端工程师"],
        cities: ["上海"],
      }),
    }),
  );
  expect(container.textContent).toContain("进行中");
});

test("pauses and resumes an active task through legal state changes", async () => {
  installApi({ tasks: [{ ...TASK, id: 7, status: "running" }] });
  mocks.post.mockImplementation(async (url: string) => {
    if (url === "/crawl-tasks/7/pause") return { data: { ...TASK, id: 7, status: "paused" } };
    if (url === "/crawl-tasks/7/resume") return { data: { ...TASK, id: 7, status: "queued" } };
    return { data: {} };
  });

  await renderPage();

  await act(async () => {
    button("暂停").click();
    await Promise.resolve();
  });
  await flush();
  expect(mocks.post).toHaveBeenCalledWith("/crawl-tasks/7/pause");
  expect(maybeButton("继续")).toBeTruthy();
  expect(maybeButton("暂停")).toBeFalsy();

  await act(async () => {
    button("继续").click();
    await Promise.resolve();
  });
  await flush();
  expect(mocks.post).toHaveBeenCalledWith("/crawl-tasks/7/resume");
  expect(maybeButton("暂停")).toBeTruthy();
  expect(maybeButton("继续")).toBeFalsy();
});

test("applies a completion event from the stream and refreshes the job list", async () => {
  mocks.post.mockResolvedValue({ data: { ...TASK, id: 9, status: "running" } });
  installApi({ taskById: { 9: { ...TASK, id: 9, status: "running" } } });
  mocks.fetch.mockResolvedValue(
    sseResponse([
      'id: 2\nevent: progress\ndata: {"sequence":2,"kind":"progress","message":"page","payload":{"progress":{"pages_completed":2,"current_page":2},"stats":{"jobs_saved":5}}}\n\n',
      'id: 3\nevent: completed\ndata: {"sequence":3,"kind":"completed","message":"done","payload":{}}\n\n',
    ]),
  );

  await renderPage();
  const jobsCallsAfterMount = mocks.get.mock.calls.filter(([url]) => url === "/jobs").length;

  await act(async () => {
    button("开始爬取").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.fetch).toHaveBeenCalled();
  const [url, init] = mocks.fetch.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/crawl-tasks/9/events");
  expect((init.headers as Record<string, string>).Authorization).toBe("Bearer test-token");
  expect((init.headers as Record<string, string>)["Last-Event-ID"]).toBeUndefined();
  expect(container.textContent).toContain("已完成");
  expect(container.textContent).toContain("已完成 2 页，已保存 5 个岗位");
  const jobsCallsAfterDone = mocks.get.mock.calls.filter(([jobUrl]) => jobUrl === "/jobs").length;
  expect(jobsCallsAfterDone).toBeGreaterThan(jobsCallsAfterMount);
});

test("falls back to polling the task when the stream fails", async () => {
  mocks.post.mockResolvedValue({ data: { ...TASK, id: 3, status: "running" } });
  installApi({
    taskById: {
      3: {
        ...TASK,
        id: 3,
        status: "completed",
        progress: { pages_completed: 4, current_page: 4 },
        stats: { jobs_saved: 9 },
      },
    },
  });
  mocks.fetch.mockRejectedValue(new TypeError("network down"));

  await renderPage();

  await act(async () => {
    button("开始爬取").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.fetch).toHaveBeenCalled();
  expect(mocks.get.mock.calls.some(([url]) => url === "/crawl-tasks/3")).toBe(true);
  expect(container.textContent).toContain("已完成");
});

// ---------------------------------------------------------------------------
// M4 matching UI
// ---------------------------------------------------------------------------

test("renders a score/verdict badge from an existing match report", async () => {
  installApi({
    jobsPage: pageWithJobs([makeJob({ id: 1 })]),
    matchesPage: {
      items: [reportFor(1, { score: 82, verdict: "strong" })],
      total: 1,
      limit: 100,
      offset: 0,
    },
  });

  await renderPage();

  expect(container.querySelector('[data-testid="match-badge-1"]')).not.toBeNull();
  expect(container.textContent).toContain("匹配度 82");
  expect(container.textContent).toContain("强匹配");
});

test("runs a single match and creates the badge", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.post.mockImplementation(async (url: string) => {
    if (url === "/jobs/1/match") {
      return { data: reportFor(1, { score: 75, verdict: "good" }) };
    }
    return { data: {} };
  });

  await renderPage();
  expect(container.querySelector('[data-testid="match-badge-1"]')).toBeNull();

  await act(async () => {
    button("匹配").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/jobs/1/match",
    expect.objectContaining({ use_llm: false }),
  );
  expect(container.querySelector('[data-testid="match-badge-1"]')).not.toBeNull();
  expect(container.textContent).toContain("匹配度 75");
  expect(container.textContent).toContain("较匹配");
});

test("shows the match detail panel with dimensions, skills, reasons and gaps", async () => {
  installApi({
    jobsPage: pageWithJobs([makeJob({ id: 1 })]),
    matchesPage: {
      items: [
        reportFor(1, {
          score: 82,
          verdict: "strong",
          dimensions: {
            skills: { score: 90, weight: 0.35, detail: "技能高度重合" },
            salary: { score: null, weight: 0.15, detail: "缺少薪资信息" },
          },
          matched_skills: ["Python", "FastAPI"],
          missing_skills: ["Kubernetes"],
          reasons: ["技能匹配良好"],
          gaps: ["缺少容器经验"],
        }),
      ],
      total: 1,
      limit: 100,
      offset: 0,
    },
  });

  await renderPage();

  await act(async () => {
    button("详情").click();
    await Promise.resolve();
  });
  await flush();

  const panel = container.querySelector('[data-testid="match-detail"]');
  expect(panel).not.toBeNull();
  const text = panel!.textContent ?? "";
  expect(text).toContain("技能");
  expect(text).toContain("90");
  expect(text).toContain("技能高度重合");
  expect(text).toContain("未评估");
  expect(text).toContain("Python");
  expect(text).toContain("FastAPI");
  expect(text).toContain("Kubernetes");
  expect(text).toContain("技能匹配良好");
  expect(text).toContain("缺少容器经验");
});

test("runs a bounded batch match and refreshes badges", async () => {
  let matches: unknown[] = [];
  installApi({
    jobsPage: pageWithJobs([makeJob({ id: 1 }), makeJob({ id: 2 })]),
    matchesPage: () => ({
      items: matches,
      total: matches.length,
      limit: 100,
      offset: 0,
    }),
  });
  mocks.post.mockImplementation(async (url: string) => {
    if (url === "/match/batch") {
      matches = [
        reportFor(1, { score: 70, verdict: "good" }),
        reportFor(2, { score: 55, verdict: "fair" }),
      ];
      return { data: { matched: 2, skipped: 0, report_ids: [51, 52] } };
    }
    return { data: {} };
  });

  await renderPage();
  expect(container.querySelector('[data-testid="match-badge-1"]')).toBeNull();

  await act(async () => {
    button("批量匹配").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/match/batch",
    expect.objectContaining({ job_ids: [1, 2] }),
  );
  expect(container.querySelector('[data-testid="match-badge-1"]')).not.toBeNull();
  expect(container.querySelector('[data-testid="match-badge-2"]')).not.toBeNull();
  const matchesCalls = mocks.get.mock.calls.filter(([url]) => url === "/matches").length;
  expect(matchesCalls).toBeGreaterThanOrEqual(2);
});

test("shows a safe message when a match request fails", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.post.mockRejectedValue(new Error("network boom"));

  await renderPage();

  await act(async () => {
    button("匹配").click();
    await Promise.resolve();
  });
  await flush();

  expect(container.textContent).toContain("匹配失败，请稍后重试。");
  expect(container.querySelector('[data-testid="match-badge-1"]')).toBeNull();
  expect(container.querySelector("img")).toBeNull();
});

// ---------------------------------------------------------------------------
// M5 materials generation UI
// ---------------------------------------------------------------------------

test("generates a greeting and shows the greeting text", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.post.mockImplementation(async (url: string, body?: { kind?: string }) => {
    if (url === "/jobs/1/materials" && body?.kind === "greeting") {
      return {
        data: materialFor(1, "greeting", { text: "您好，我是张三，希望能进一步沟通。" }),
      };
    }
    return { data: {} };
  });

  await renderPage();

  await act(async () => {
    button("生成招呼语").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/jobs/1/materials",
    expect.objectContaining({ kind: "greeting", use_llm: false }),
  );
  expect(container.textContent).toContain("您好，我是张三，希望能进一步沟通。");
  expect(maybeButton("复制")).toBeTruthy();
});

test("generates a tailored resume and shows summary + skills preview", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.post.mockImplementation(async (url: string, body?: { kind?: string }) => {
    if (url === "/jobs/1/materials" && body?.kind === "tailored_resume") {
      return {
        data: materialFor(1, "tailored_resume", {
          content: {
            summary: "面向 Acme 的 Python Engineer 岗位，重点突出 Python 技能。",
            skills: [
              { name: "Python", keywords: ["FastAPI", "SQLAlchemy"] },
              "Docker",
            ],
          },
        }),
      };
    }
    return { data: {} };
  });

  await renderPage();

  await act(async () => {
    button("生成定制简历").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/jobs/1/materials",
    expect.objectContaining({ kind: "tailored_resume", use_llm: false }),
  );
  const preview = container.querySelector('[data-testid="tailored-resume-preview"]');
  expect(preview).not.toBeNull();
  const text = preview!.textContent ?? "";
  expect(text).toContain("面向 Acme 的 Python Engineer 岗位");
  expect(text).toContain("Python");
  expect(text).toContain("FastAPI");
  expect(text).toContain("SQLAlchemy");
  expect(text).toContain("Docker");
});

test("copies the generated greeting to the clipboard", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    value: { writeText },
    configurable: true,
  });
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.post.mockResolvedValue({
    data: materialFor(1, "greeting", { text: "您好，复制这段招呼语。" }),
  });

  await renderPage();

  await act(async () => {
    button("生成招呼语").click();
    await Promise.resolve();
  });
  await flush();
  await act(async () => {
    button("复制").click();
    await Promise.resolve();
  });
  await flush();

  expect(writeText).toHaveBeenCalledWith("您好，复制这段招呼语。");
  expect(container.textContent).toContain("已复制");
});

test("shows a safe fallback message when material generation fails", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.post.mockRejectedValue(
    new Error("network <img src=x onerror=alert(1)> boom"),
  );

  await renderPage();

  await act(async () => {
    button("生成招呼语").click();
    await Promise.resolve();
  });
  await flush();

  expect(container.textContent).toContain("生成失败，请稍后重试。");
  expect(container.textContent).not.toContain("boom");
  expect(container.querySelector("img")).toBeNull();
});

test("renders generated greeting markup as safe text, never HTML", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.post.mockResolvedValue({
    data: materialFor(1, "greeting", {
      text: "您好 <img src=x onerror=alert(1)> 世界",
    }),
  });

  await renderPage();

  await act(async () => {
    button("生成招呼语").click();
    await Promise.resolve();
  });
  await flush();

  expect(container.textContent).toContain("您好 <img src=x onerror=alert(1)> 世界");
  expect(container.querySelector("img")).toBeNull();
});

test("regenerating replaces the greeting with fresh text", async () => {
  let calls = 0;
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.post.mockImplementation(async (_url: string, body?: { kind?: string }) => {
    if (body?.kind === "greeting") {
      calls += 1;
      return { data: materialFor(1, "greeting", { text: `第 ${calls} 次生成的招呼语` }) };
    }
    return { data: {} };
  });

  await renderPage();

  await act(async () => {
    button("生成招呼语").click();
    await Promise.resolve();
  });
  await flush();
  expect(container.textContent).toContain("第 1 次生成的招呼语");

  await act(async () => {
    button("生成招呼语").click();
    await Promise.resolve();
  });
  await flush();
  expect(container.textContent).toContain("第 2 次生成的招呼语");
});

// ---------------------------------------------------------------------------
// M6 prepare-to-board action from the job pool
// ---------------------------------------------------------------------------

test("prepares an application from a job and navigates to the board", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  appMocks.prepareApplication.mockResolvedValue({
    application: { id: 1, job_id: 1, status: "preparing" },
    job_url: "https://example.com/job/1",
    materials: {},
  });

  await renderPage();
  expect(container.querySelector('[data-testid="location"]')?.textContent).toBe("/");

  await act(async () => {
    button("准备投递").click();
    await Promise.resolve();
  });
  await flush();

  expect(appMocks.prepareApplication).toHaveBeenCalledWith({ job_id: 1 });
  expect(container.querySelector('[data-testid="location"]')?.textContent).toBe(
    "/applications",
  );
});

test("shows a safe message when preparing an application fails", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  appMocks.prepareApplication.mockRejectedValue(
    new Error("network <img src=x onerror=alert(1)> boom"),
  );

  await renderPage();

  await act(async () => {
    button("准备投递").click();
    await Promise.resolve();
  });
  await flush();

  expect(appMocks.prepareApplication).toHaveBeenCalledWith({ job_id: 1 });
  expect(container.textContent).toContain("准备投递失败，请稍后重试。");
  expect(container.textContent).not.toContain("boom");
  expect(container.querySelector("img")).toBeNull();
  expect(container.querySelector('[data-testid="location"]')?.textContent).toBe("/");
});

// ---------------------------------------------------------------------------
// M7 multi-site selection
// ---------------------------------------------------------------------------

const SITE_SESSIONS = [
  { site: "boss", status: "ready", last_error: null, updated_at: null },
  { site: "liepin", status: "needs_login", last_error: null, updated_at: null },
  { site: "shixiseng", status: "expired", last_error: "会话已过期", updated_at: null },
];

test("defaults to boss and lists every supported crawl site", async () => {
  installApi({ sessions: SITE_SESSIONS });

  await renderPage();

  // Boss is the default selected site and its session status is shown.
  expect(container.textContent).toContain("Boss 直聘");
  expect(container.textContent).toContain("已就绪");
  // Every supported site is a selectable label.
  expect(maybeButton("Boss 直聘")).toBeTruthy();
  expect(maybeButton("猎聘")).toBeTruthy();
  expect(maybeButton("实习僧")).toBeTruthy();
});

test("switching to liepin re-queries its session and creates liepin tasks", async () => {
  installApi({
    sessions: SITE_SESSIONS,
    sessionsBySite: {
      liepin: [
        { site: "liepin", status: "needs_login", last_error: null, updated_at: null },
      ],
    },
  });
  mocks.post.mockResolvedValue({
    data: { ...TASK, id: 11, site: "liepin", status: "running" },
  });
  mocks.fetch.mockRejectedValue(new TypeError("stream unavailable"));

  await renderPage();

  await act(async () => {
    maybeButton("猎聘")!.click();
    await Promise.resolve();
  });
  await flush();

  // The session re-query carries the newly selected site.
  expect(mocks.get).toHaveBeenCalledWith(
    "/site-sessions",
    expect.objectContaining({ params: { site: "liepin" } }),
  );
  // Labels/status follow the selected site.
  expect(container.textContent).toContain("猎聘");
  expect(container.textContent).toContain("需要登录");

  await act(async () => {
    button("开始爬取").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/crawl-tasks",
    expect.objectContaining({ site: "liepin" }),
  );
});

test("switching to shixiseng re-queries its session and creates shixiseng tasks", async () => {
  installApi({
    sessions: SITE_SESSIONS,
    sessionsBySite: {
      shixiseng: [
        {
          site: "shixiseng",
          status: "expired",
          last_error: "会话已过期",
          updated_at: null,
        },
      ],
    },
  });
  mocks.post.mockResolvedValue({
    data: { ...TASK, id: 12, site: "shixiseng", status: "running" },
  });
  mocks.fetch.mockRejectedValue(new TypeError("stream unavailable"));

  await renderPage();

  await act(async () => {
    maybeButton("实习僧")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.get).toHaveBeenCalledWith(
    "/site-sessions",
    expect.objectContaining({ params: { site: "shixiseng" } }),
  );
  expect(container.textContent).toContain("实习僧");
  expect(container.textContent).toContain("已过期");

  await act(async () => {
    button("开始爬取").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/crawl-tasks",
    expect.objectContaining({ site: "shixiseng" }),
  );
});

test("job list site filter offers every supported site", async () => {
  installApi({ sessions: SITE_SESSIONS });

  await renderPage();

  const select = container.querySelector<HTMLSelectElement>(
    'select[aria-label="岗位站点"]',
  );
  expect(select).not.toBeNull();
  const labels = Array.from(select!.querySelectorAll("option")).map(
    (option) => option.textContent,
  );
  expect(labels).toContain("Boss 直聘");
  expect(labels).toContain("猎聘");
  expect(labels).toContain("实习僧");
});

test("keeps the UI safe when switching site cannot load its session", async () => {
  installApi({ sessions: SITE_SESSIONS });

  await renderPage();

  mocks.get.mockImplementationOnce(async () => {
    throw new Error("network <img src=x onerror=alert(1)> boom");
  });

  await act(async () => {
    maybeButton("猎聘")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(container.textContent).toContain("站点会话状态加载失败，请刷新重试。");
  expect(container.textContent).not.toContain("boom");
  expect(container.querySelector("img")).toBeNull();
  // The selector remains usable after a failed refresh.
  expect(maybeButton("实习僧")).toBeTruthy();
});

test("switching site scopes the job list query to the selected site", async () => {
  installApi({
    sessions: SITE_SESSIONS,
    sessionsBySite: {
      liepin: [
        { site: "liepin", status: "needs_login", last_error: null, updated_at: null },
      ],
    },
  });

  await renderPage();

  // Default behavior: the initial /jobs load is unscoped (all sites) because
  // the manual 岗位站点 filter starts empty.
  const jobCallsAtMount = mocks.get.mock.calls.filter(([url]) => url === "/jobs");
  expect(jobCallsAtMount.length).toBeGreaterThan(0);
  expect(jobCallsAtMount[0][1]?.params?.site).toBeUndefined();

  await act(async () => {
    maybeButton("猎聘")!.click();
    await Promise.resolve();
  });
  await flush();

  // Switching the crawl site re-queries /jobs scoped to the chosen site.
  const jobCalls = mocks.get.mock.calls.filter(([url]) => url === "/jobs");
  const lastJobCall = jobCalls[jobCalls.length - 1];
  expect(lastJobCall[1]?.params?.site).toBe("liepin");

  // The manual 岗位站点 filter mirrors the selected crawl site.
  const select = container.querySelector<HTMLSelectElement>(
    'select[aria-label="岗位站点"]',
  );
  expect(select?.value).toBe("liepin");
});

test("switching site resets the task panel so it never acts on another site's task", async () => {
  installApi({
    sessions: SITE_SESSIONS,
    tasks: [{ ...TASK, id: 31, site: "boss", status: "running" }],
  });

  await renderPage();
  // The default (boss) task is shown initially.
  expect(container.querySelector('[data-testid="task-panel"]')).not.toBeNull();

  await act(async () => {
    maybeButton("猎聘")!.click();
    await Promise.resolve();
  });
  await flush();

  // Switching to a site with no task clears the old site's task panel.
  expect(container.querySelector('[data-testid="task-panel"]')).toBeNull();
});

// ---------------------------------------------------------------------------
// M8 site memory + onboarding stepper
// ---------------------------------------------------------------------------

test("restores a stored crawl site from localStorage", async () => {
  localStorage.setItem("jobpilot.site", "liepin");
  installApi({ sessions: SITE_SESSIONS });

  await renderPage();

  // The restored site is the selected one; its label/status follow suit.
  const liepinButton = maybeButton("猎聘");
  expect(liepinButton).toBeTruthy();
  expect(liepinButton!.getAttribute("aria-pressed")).toBe("true");
  expect(container.textContent).toContain("猎聘：需要登录");
  // Stepper step 1 shows the restored site as the chosen site.
  expect(
    container.querySelector('[data-testid="session-step-1"]')?.textContent,
  ).toContain("猎聘");
});

test("persists the selected crawl site when switching sites", async () => {
  installApi({ sessions: SITE_SESSIONS });

  await renderPage();
  expect(localStorage.getItem("jobpilot.site")).toBeNull();

  await act(async () => {
    maybeButton("猎聘")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(localStorage.getItem("jobpilot.site")).toBe("liepin");
});

test("stepper marks login done and crawl current when the session is ready", async () => {
  installApi({
    sessions: [{ site: "boss", status: "ready", last_error: null, updated_at: null }],
  });

  await renderPage();

  expect(
    container.querySelector('[data-testid="session-step-1"]')?.getAttribute("data-state"),
  ).toBe("done");
  const step2 = container.querySelector('[data-testid="session-step-2"]');
  expect(step2).not.toBeNull();
  expect(step2!.getAttribute("data-state")).toBe("done");
  expect(
    container.querySelector('[data-testid="session-step-3"]')?.getAttribute("data-state"),
  ).toBe("current");
  // The login explainer is hidden once the session is ready.
  expect(container.textContent).not.toContain("登录会在有头浏览器中完成");
});

test("stepper asks the user to log in while the session is not ready", async () => {
  installApi({
    sessions: [{ site: "boss", status: "needs_login", last_error: null, updated_at: null }],
  });

  await renderPage();

  expect(
    container.querySelector('[data-testid="session-step-2"]')?.getAttribute("data-state"),
  ).toBe("current");
  expect(
    container.querySelector('[data-testid="session-step-3"]')?.getAttribute("data-state"),
  ).toBe("pending");
  expect(container.textContent).toContain(
    "登录会在有头浏览器中完成，由你本人操作；不会代填、也不会绕过验证码。",
  );
  // Existing status text and login button remain unchanged alongside the stepper.
  expect(maybeButton("登录 Boss 直聘")).toBeTruthy();
  expect(container.textContent).toContain("需要登录");
});

// ---------------------------------------------------------------------------
// Command-palette intents (?intent=crawl / ?intent=match)
// ---------------------------------------------------------------------------

test("runs a crawl action from the intent query and removes the intent", async () => {
  mocks.post.mockResolvedValue({ data: { ...TASK, id: 21, status: "running" } });
  installApi({
    sessions: [{ site: "boss", status: "ready", last_error: null, updated_at: null }],
    taskById: { 21: { ...TASK, id: 21, status: "running" } },
  });
  mocks.fetch.mockRejectedValue(new TypeError("stream unavailable"));

  await renderPage("/jobs?intent=crawl");
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/crawl-tasks",
    expect.objectContaining({ site: "boss" }),
  );
  const location = container.querySelector('[data-testid="location"]')?.textContent ?? "";
  expect(location).toBe("/jobs");
});

test("runs a batch match from the intent query and removes the intent", async () => {
  installApi({
    jobsPage: pageWithJobs([makeJob({ id: 1 }), makeJob({ id: 2 })]),
  });
  mocks.post.mockImplementation(async (url: string) => {
    if (url === "/match/batch") {
      return { data: { matched: 2, skipped: 0, report_ids: [51, 52] } };
    }
    return { data: {} };
  });

  await renderPage("/jobs?intent=match");
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/match/batch",
    expect.objectContaining({ job_ids: [1, 2] }),
  );
  const location = container.querySelector('[data-testid="location"]')?.textContent ?? "";
  expect(location).toBe("/jobs");
});

test("does not crawl from the intent when the site session is not ready", async () => {
  installApi({
    sessions: [{ site: "boss", status: "needs_login", last_error: null, updated_at: null }],
  });

  await renderPage("/jobs?intent=crawl");
  await flush();

  expect(mocks.post).not.toHaveBeenCalledWith("/crawl-tasks", expect.anything());
  const location = container.querySelector('[data-testid="location"]')?.textContent ?? "";
  expect(location).toBe("/jobs");
});

// ---------------------------------------------------------------------------
// M9 URL <-> filter synchronization
// ---------------------------------------------------------------------------

test("seeds filter state and the job query from the URL on mount", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });

  await renderPage(
    "/jobs?site=liepin&title=Go&company=Acme&location=%E5%8C%97%E4%BA%AC&offset=2",
  );

  // The selected crawl site reflects the URL.
  const liepinButton = maybeButton("猎聘");
  expect(liepinButton).toBeTruthy();
  expect(liepinButton!.getAttribute("aria-pressed")).toBe("true");
  // The manual 岗位站点 filter mirrors it so the list stays scoped.
  const select = container.querySelector<HTMLSelectElement>(
    'select[aria-label="岗位站点"]',
  );
  expect(select?.value).toBe("liepin");
  // The filter inputs reflect the URL values.
  expect(inputByLabel("岗位关键词").value).toBe("Go");
  expect(inputByLabel("公司").value).toBe("Acme");
  expect(inputByLabel("城市").value).toBe("北京");
  // listJobs is queried with every URL filter, including the offset.
  const jobCall = mocks.get.mock.calls.filter(([url]) => url === "/jobs").pop();
  expect(jobCall?.[1]?.params).toMatchObject({
    site: "liepin",
    title: "Go",
    company: "Acme",
    location: "北京",
    offset: 2,
  });
});

test("applying filters writes them into the URL query", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });

  await renderPage();

  act(() => {
    fireEvent.change(inputByLabel("岗位关键词"), { target: { value: "Go" } });
    fireEvent.change(inputByLabel("公司"), { target: { value: "Acme" } });
    fireEvent.change(inputByLabel("城市"), { target: { value: "北京" } });
  });

  await act(async () => {
    button("筛选").click();
    await Promise.resolve();
  });
  await flush();

  const location = container.querySelector('[data-testid="location"]')?.textContent ?? "";
  const search = decodeURIComponent(location);
  expect(search).toContain("title=Go");
  expect(search).toContain("company=Acme");
  expect(search).toContain("location=北京");
});

test("pagination writes the offset into the URL query", async () => {
  installApi({
    jobsPage: { items: [makeJob({ id: 1 })], total: 25, limit: 10, offset: 0 },
  });

  await renderPage();

  await act(async () => {
    button("下一页").click();
    await Promise.resolve();
  });
  await flush();

  const location = container.querySelector('[data-testid="location"]')?.textContent ?? "";
  expect(location).toContain("offset=10");
  const jobCall = mocks.get.mock.calls.filter(([url]) => url === "/jobs").pop();
  expect(jobCall?.[1]?.params?.offset).toBe(10);
});

test("site switch updates site in the URL while keeping other filter params", async () => {
  installApi({ sessions: SITE_SESSIONS });

  await renderPage("/jobs?title=Go&company=Acme&location=%E5%8C%97%E4%BA%AC");

  await act(async () => {
    maybeButton("猎聘")!.click();
    await Promise.resolve();
  });
  await flush();

  const location = container.querySelector('[data-testid="location"]')?.textContent ?? "";
  const search = decodeURIComponent(location);
  expect(search).toContain("site=liepin");
  expect(search).toContain("title=Go");
  expect(search).toContain("company=Acme");
  expect(search).toContain("location=北京");
});

// ---------------------------------------------------------------------------
// M10 saved job filter views
// ---------------------------------------------------------------------------

function storedViews(): unknown[] {
  const raw = localStorage.getItem("jobpilot.jobViews");
  if (!raw) return [];
  const parsed: unknown = JSON.parse(raw);
  return Array.isArray(parsed) ? parsed : [];
}

test("saves the current filters as a named view", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });

  await renderPage();

  // Open the inline save-view popover.
  await act(async () => {
    button("保存当前视图").click();
    await Promise.resolve();
  });
  await flush();

  // Enter a (padded) name and submit.
  act(() => {
    fireEvent.change(inputByLabel("视图名称"), { target: { value: "  上海前端  " } });
  });
  await act(async () => {
    button("保存").click();
    await Promise.resolve();
  });
  await flush();

  const stored = storedViews();
  expect(stored).toHaveLength(1);
  expect(stored[0]).toMatchObject({ name: "上海前端" });
  // The saved view renders as a chip next to the filters.
  expect(container.textContent).toContain("上海前端");
});

test("applies a saved view to the job query and the URL", async () => {
  localStorage.setItem(
    "jobpilot.jobViews",
    JSON.stringify([
      {
        id: "view-1",
        name: "上海 Go",
        site: "liepin",
        title: "Go",
        company: "Acme",
        location: "上海",
      },
    ]),
  );
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });

  await renderPage();

  await act(async () => {
    button("上海 Go").click();
    await Promise.resolve();
  });
  await flush();

  const jobCall = mocks.get.mock.calls.filter(([url]) => url === "/jobs").pop();
  expect(jobCall?.[1]?.params).toMatchObject({
    site: "liepin",
    title: "Go",
    company: "Acme",
    location: "上海",
  });
  const location = container.querySelector('[data-testid="location"]')?.textContent ?? "";
  const search = decodeURIComponent(location);
  expect(search).toContain("site=liepin");
  expect(search).toContain("title=Go");
  expect(search).toContain("company=Acme");
  expect(search).toContain("location=上海");
});

test("deletes a saved view from storage and the UI", async () => {
  localStorage.setItem(
    "jobpilot.jobViews",
    JSON.stringify([
      { id: "view-1", name: "上海 Go", site: "", title: "Go", company: "", location: "" },
    ]),
  );
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });

  await renderPage();
  expect(container.textContent).toContain("上海 Go");

  const remove = container.querySelector<HTMLButtonElement>(
    'button[aria-label="删除视图:上海 Go"]',
  );
  expect(remove).not.toBeNull();

  await act(async () => {
    remove!.click();
    await Promise.resolve();
  });
  await flush();

  expect(storedViews()).toHaveLength(0);
  expect(container.textContent).not.toContain("上海 Go");
});

// ---------------------------------------------------------------------------
// M11 batch selection + "match selected"
// ---------------------------------------------------------------------------

test("matches only the selected jobs and clears the selection", async () => {
  installApi({
    jobsPage: pageWithJobs([
      makeJob({ id: 1 }),
      makeJob({ id: 2 }),
      makeJob({ id: 3 }),
    ]),
  });
  mocks.post.mockImplementation(async (url: string) => {
    if (url === "/match/batch") {
      return { data: { matched: 2, skipped: 0, report_ids: [51, 52] } };
    }
    return { data: {} };
  });

  await renderPage();

  await act(async () => {
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-1"]')!,
    );
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-2"]')!,
    );
    await Promise.resolve();
  });
  await flush();

  // Count text reflects the two checked jobs.
  expect(container.textContent).toContain("已选 2 个");

  await act(async () => {
    button("匹配所选（2）").click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/match/batch",
    expect.objectContaining({ job_ids: [1, 2], use_llm: false }),
  );

  // Selection is cleared after a successful match, so the count text is gone.
  expect(container.textContent).not.toContain("已选 2 个");
  expect(
    container.querySelector<HTMLInputElement>('[data-testid="select-job-1"]')?.checked,
  ).toBe(false);
});

test("全选当前页 selects every visible job id", async () => {
  installApi({
    jobsPage: pageWithJobs([
      makeJob({ id: 1 }),
      makeJob({ id: 2 }),
      makeJob({ id: 3 }),
    ]),
  });

  await renderPage();

  const selectAll = container.querySelector<HTMLInputElement>(
    'input[aria-label="全选当前页"]',
  );
  expect(selectAll).not.toBeNull();

  await act(async () => {
    fireEvent.click(selectAll!);
    await Promise.resolve();
  });
  await flush();

  expect(container.textContent).toContain("已选 3 个");
  for (const id of [1, 2, 3]) {
    expect(
      container.querySelector<HTMLInputElement>(`[data-testid="select-job-${id}"]`)
        ?.checked,
    ).toBe(true);
  }
});

test("clears the selection when filters or the page change", async () => {
  installApi({
    jobsPage: {
      items: [makeJob({ id: 1 }), makeJob({ id: 2 })],
      total: 25,
      limit: 10,
      offset: 0,
    },
  });

  await renderPage();

  // Select a job, then change page — selection is dropped.
  await act(async () => {
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-1"]')!,
    );
    await Promise.resolve();
  });
  await flush();
  expect(container.textContent).toContain("已选 1 个");

  await act(async () => {
    button("下一页").click();
    await Promise.resolve();
  });
  await flush();
  expect(container.textContent).not.toContain("已选 1 个");

  // Select again, then apply a filter — selection is dropped.
  await act(async () => {
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-2"]')!,
    );
    await Promise.resolve();
  });
  await flush();
  expect(container.textContent).toContain("已选 1 个");

  act(() => {
    fireEvent.change(inputByLabel("岗位关键词"), { target: { value: "Go" } });
  });
  await act(async () => {
    button("筛选").click();
    await Promise.resolve();
  });
  await flush();

  expect(container.textContent).not.toContain("已选 1 个");
  expect(
    container.querySelector<HTMLInputElement>('[data-testid="select-job-2"]')?.checked,
  ).toBe(false);
});

// ---------------------------------------------------------------------------
// M12 side-by-side job comparison
// ---------------------------------------------------------------------------

test("compares two selected jobs and highlights the best salary and match score", async () => {
  installApi({
    jobsPage: pageWithJobs([
      makeJob({ id: 1, title: "Alpha Engineer", salary_text: null, salary_max: 30000 }),
      makeJob({ id: 2, title: "Beta Engineer", salary_text: null, salary_max: 25000 }),
    ]),
    matchesPage: {
      items: [
        reportFor(1, { score: 70, verdict: "good" }),
        reportFor(2, { score: 88, verdict: "strong" }),
      ],
      total: 2,
      limit: 100,
      offset: 0,
    },
  });

  await renderPage();

  await act(async () => {
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-1"]')!,
    );
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-2"]')!,
    );
    await Promise.resolve();
  });
  await flush();

  const compare = button("对比所选（2）");
  expect(compare.disabled).toBe(false);

  await act(async () => {
    compare.click();
    await Promise.resolve();
  });
  await flush();

  const dialog = container.querySelector('[role="dialog"]');
  expect(dialog).not.toBeNull();
  const text = dialog!.textContent ?? "";
  expect(text).toContain("Alpha Engineer");
  expect(text).toContain("Beta Engineer");
  expect(text).toContain("最多对比 4 个岗位");

  // The higher match score (88) is the highlighted best cell, not the lower one.
  const bestScore = dialog!.querySelector('[data-row="match"][data-best="true"]');
  expect(bestScore).not.toBeNull();
  expect(bestScore!.textContent).toContain("88");
  // The higher salary_max (30000) is highlighted too.
  const bestSalary = dialog!.querySelector('[data-row="salary"][data-best="true"]');
  expect(bestSalary).not.toBeNull();
  expect(bestSalary!.textContent).toContain("30000");
});

test("closes the compare dialog with Escape and keeps the selection", async () => {
  installApi({
    jobsPage: pageWithJobs([
      makeJob({ id: 1, title: "Alpha" }),
      makeJob({ id: 2, title: "Beta" }),
    ]),
    matchesPage: {
      items: [reportFor(1, { score: 60 }), reportFor(2, { score: 75 })],
      total: 2,
      limit: 100,
      offset: 0,
    },
  });

  await renderPage();

  await act(async () => {
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-1"]')!,
    );
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-2"]')!,
    );
    await Promise.resolve();
  });
  await flush();

  await act(async () => {
    button("对比所选（2）").click();
    await Promise.resolve();
  });
  await flush();
  expect(container.querySelector('[role="dialog"]')).not.toBeNull();

  await act(async () => {
    fireEvent.keyDown(document, { key: "Escape" });
    await Promise.resolve();
  });
  await flush();

  expect(container.querySelector('[role="dialog"]')).toBeNull();
  // Closing the dialog leaves the selection untouched.
  expect(
    container.querySelector<HTMLInputElement>('[data-testid="select-job-1"]')?.checked,
  ).toBe(true);
  expect(
    container.querySelector<HTMLInputElement>('[data-testid="select-job-2"]')?.checked,
  ).toBe(true);
});

test("disables the compare button outside the 2–4 selection range", async () => {
  installApi({
    jobsPage: pageWithJobs(
      [1, 2, 3, 4, 5].map((id) => makeJob({ id, title: `Job ${id}` })),
    ),
  });

  await renderPage();

  // N = 1: disabled with the minimum hint.
  await act(async () => {
    fireEvent.click(
      container.querySelector<HTMLInputElement>('[data-testid="select-job-1"]')!,
    );
    await Promise.resolve();
  });
  await flush();
  const withOne = button("对比所选（1）");
  expect(withOne.disabled).toBe(true);
  expect(withOne.getAttribute("title")).toBe("至少选择 2 个岗位");

  // N = 5: still disabled, now with the maximum hint.
  await act(async () => {
    for (const id of [2, 3, 4, 5]) {
      fireEvent.click(
        container.querySelector<HTMLInputElement>(`[data-testid="select-job-${id}"]`)!,
      );
    }
    await Promise.resolve();
  });
  await flush();
  const withFive = button("对比所选（5）");
  expect(withFive.disabled).toBe(true);
  expect(withFive.getAttribute("title")).toBe("最多对比 4 个岗位");

  // A disabled control cannot open the dialog.
  await act(async () => {
    withFive.click();
    await Promise.resolve();
  });
  await flush();
  expect(container.querySelector('[role="dialog"]')).toBeNull();
});

// ---------------------------------------------------------------------------
// Data export controls (jobs / matches)
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Job detail drawer
// ---------------------------------------------------------------------------

test("opens the job detail dialog with JD, company, contact and address, then closes with Escape", async () => {
  installApi({
    jobsPage: pageWithJobs([
      makeJob({
        id: 1,
        jd: "负责后端服务开发\n参与架构设计与性能优化",
        company_info: "Acme 是一家专注效率工具的科技公司。",
        detail: {
          contact_name: "张三",
          contact_title: "HR",
          address: "上海市浦东新区世纪大道 100 号",
          benefits: ["五险一金", "带薪年假"],
          company_industry: "互联网",
          company_scale: "500-999人",
          company_stage: "C轮",
        },
      }),
    ]),
  });

  await renderPage();

  await act(async () => {
    container
      .querySelector<HTMLButtonElement>('[data-testid="job-detail-1"]')!
      .click();
    await Promise.resolve();
  });
  await flush();

  const dialog = container.querySelector('[role="dialog"]');
  expect(dialog).not.toBeNull();
  const text = dialog!.textContent ?? "";
  expect(text).toContain("负责后端服务开发");
  expect(text).toContain("参与架构设计与性能优化");
  expect(text).toContain("Acme 是一家专注效率工具的科技公司。");
  expect(text).toContain("张三");
  expect(text).toContain("上海市浦东新区世纪大道 100 号");
  expect(text).toContain("五险一金");

  await act(async () => {
    fireEvent.keyDown(document, { key: "Escape" });
    await Promise.resolve();
  });
  await flush();
  expect(container.querySelector('[role="dialog"]')).toBeNull();
});

test("shows 暂无更多详情 in the job detail dialog when no extra info exists", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });

  await renderPage();

  await act(async () => {
    container
      .querySelector<HTMLButtonElement>('[data-testid="job-detail-1"]')!
      .click();
    await Promise.resolve();
  });
  await flush();

  const dialog = container.querySelector('[role="dialog"]');
  expect(dialog).not.toBeNull();
  expect(dialog!.textContent).toContain("暂无更多详情");
});

test("exports jobs and matches through the download helper", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.downloadExportData.mockResolvedValue("jobpilot-jobs.csv");

  await renderPage();

  await act(async () => {
    container
      .querySelector<HTMLButtonElement>('[data-testid="export-jobs-csv"]')!
      .click();
    await Promise.resolve();
  });
  await flush();
  expect(mocks.downloadExportData).toHaveBeenCalledWith("jobs", "csv");

  await act(async () => {
    container
      .querySelector<HTMLButtonElement>('[data-testid="export-matches-json"]')!
      .click();
    await Promise.resolve();
  });
  await flush();
  expect(mocks.downloadExportData).toHaveBeenCalledWith("matches", "json");
});

test("exports the standalone HTML match report through the client helper", async () => {
  installApi({ jobsPage: pageWithJobs([makeJob({ id: 1 })]) });
  mocks.downloadMatchReport.mockResolvedValue("jobpilot-match-report.html");

  await renderPage();

  await act(async () => {
    container
      .querySelector<HTMLButtonElement>('[data-testid="export-match-report"]')!
      .click();
    await Promise.resolve();
  });
  await flush();
  expect(mocks.downloadMatchReport).toHaveBeenCalledTimes(1);
});
