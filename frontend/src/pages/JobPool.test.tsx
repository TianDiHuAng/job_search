/**
 * JobPool page tests: job list rendering, task creation, pause/resume controls,
 * SSE completion handling and the polling fallback. The network layer (axios
 * client + global fetch) is fully mocked so no real request is issued.
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { fireEvent } from "@testing-library/react";

import JobPool from "./JobPool";

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  fetch: vi.fn(),
}));

vi.mock("../api/client", () => ({
  default: { get: mocks.get, post: mocks.post, put: mocks.put },
  getStoredToken: () => "test-token",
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

let container: HTMLDivElement;
let root: Root;

interface ApiSetup {
  sessions?: unknown[];
  preference?: unknown;
  tasks?: unknown[];
  jobsPage?: unknown;
  taskById?: Record<number, unknown>;
}

function installApi(setup: ApiSetup = {}): void {
  mocks.get.mockImplementation(async (url: string) => {
    if (url === "/site-sessions") {
      return { data: setup.sessions ?? [{ site: "boss", status: "ready", last_error: null, updated_at: null }] };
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
    return { data: {} };
  });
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

async function renderPage(): Promise<void> {
  await act(async () => {
    root.render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <JobPool />
      </MemoryRouter>,
    );
    await Promise.resolve();
  });
  await flush();
}

beforeEach(() => {
  mocks.get.mockReset();
  mocks.post.mockReset();
  mocks.put.mockReset();
  mocks.fetch.mockReset();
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
