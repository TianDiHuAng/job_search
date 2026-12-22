/**
 * Applications kanban board tests. The network layer (the shared axios client)
 * is fully mocked, so no real request is issued. Every backend text value —
 * including job titles that contain markup — must render as plain React text.
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { fireEvent } from "@testing-library/react";

import Applications from "./Applications";

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  downloadExportData: vi.fn(),
}));

vi.mock("../api/client", () => ({
  default: {
    get: mocks.get,
    post: mocks.post,
    patch: mocks.patch,
    delete: mocks.del,
  },
  downloadExportData: mocks.downloadExportData,
}));

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

let container: HTMLDivElement;
let root: Root;

function makeApplication(overrides: Record<string, unknown> = {}) {
  const id = (overrides.id as number | undefined) ?? 1;
  return {
    id,
    job_id: id,
    resume_id: null,
    status: "saved",
    notes: "",
    applied_at: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    job: {
      id,
      title: "Python Engineer",
      company: "Acme",
      city: "上海",
      url: "https://example.com/job/1",
      site: "boss",
    },
    score: 82,
    events: [],
    ...overrides,
  };
}

function pageOf(items: unknown[]) {
  return { items, total: items.length, limit: 100, offset: 0 };
}

function material(kind: string, overrides: Record<string, unknown> = {}) {
  return {
    id: 900,
    job_id: 1,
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

/** Install a mocked `GET /api/applications` returning the given live list. */
function serveApplications(items: unknown[]): void {
  mocks.get.mockImplementation(async (url: string) => {
    if (url === "/applications") {
      return { data: pageOf(items) };
    }
    return { data: {} };
  });
}

async function flush(times = 12): Promise<void> {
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
        <Applications />
      </MemoryRouter>,
    );
    await Promise.resolve();
  });
  await flush();
}

function byTestId<T extends HTMLElement = HTMLElement>(id: string): T | null {
  return container.querySelector<T>(`[data-testid="${id}"]`);
}

beforeEach(() => {
  mocks.get.mockReset();
  mocks.post.mockReset();
  mocks.patch.mockReset();
  mocks.del.mockReset();
  mocks.downloadExportData.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

test("renders applications grouped into their status columns", async () => {
  serveApplications([
    makeApplication({ id: 1, status: "saved", job: { id: 1, title: "前端工程师", company: "Alpha", city: "上海", url: "https://example.com/1", site: "boss" }, score: 90 }),
    makeApplication({ id: 2, status: "applied", job: { id: 2, title: "后端工程师", company: "Beta", city: "北京", url: "https://example.com/2", site: "boss" }, score: 70 }),
    makeApplication({ id: 3, status: "offer", job: { id: 3, title: "全栈工程师", company: "Gamma", city: null, url: "https://example.com/3", site: "boss" }, score: null }),
  ]);

  await renderPage();

  expect(byTestId("column-saved")).not.toBeNull();
  expect(byTestId("column-preparing")).not.toBeNull();
  expect(byTestId("column-applied")).not.toBeNull();
  expect(byTestId("column-interviewing")).not.toBeNull();
  expect(byTestId("column-offer")).not.toBeNull();
  expect(byTestId("column-rejected")).not.toBeNull();
  expect(byTestId("column-archived")).not.toBeNull();

  expect(byTestId("column-saved")!.textContent).toContain("前端工程师");
  expect(byTestId("column-saved")!.textContent).toContain("Alpha");
  expect(byTestId("column-saved")!.textContent).toContain("90");
  expect(byTestId("column-applied")!.textContent).toContain("后端工程师");
  expect(byTestId("column-applied")!.textContent).toContain("Beta");
  expect(byTestId("column-offer")!.textContent).toContain("全栈工程师");
  expect(container.textContent).not.toContain("undefined");
});

test("moves an application to a new status and refetches the board", async () => {
  let apps = [makeApplication({ id: 1, status: "saved" })];
  mocks.get.mockImplementation(async (url: string) =>
    url === "/applications" ? { data: pageOf(apps) } : { data: {} },
  );
  mocks.patch.mockImplementation(async (_url: string, body: { status?: string }) => {
    apps = apps.map((app) =>
      app.id === 1 && body.status ? { ...app, status: body.status } : app,
    );
    return { data: apps[0] };
  });

  await renderPage();
  expect(byTestId("column-saved")!.textContent).toContain("Python Engineer");

  await act(async () => {
    fireEvent.change(byTestId<HTMLSelectElement>("status-select-1")!, {
      target: { value: "applied" },
    });
    await Promise.resolve();
  });
  await flush();

  expect(mocks.patch).toHaveBeenCalledWith("/applications/1", { status: "applied" });
  const getCalls = mocks.get.mock.calls.filter(([url]) => url === "/applications");
  expect(getCalls.length).toBeGreaterThanOrEqual(2);
  expect(byTestId("column-applied")!.textContent).toContain("Python Engineer");
  expect(byTestId("column-saved")!.textContent).not.toContain("Python Engineer");
});

/** Minimal HTML5 DataTransfer stub for jsdom, which doesn't implement it. */
function dataTransferStub() {
  const store: Record<string, string> = {};
  return {
    effectAllowed: "",
    dropEffect: "",
    setData(format: string, value: string) {
      store[format] = value;
    },
    getData(format: string) {
      return store[format] ?? "";
    },
  };
}

test("moves a card between columns via drag and drop with an optimistic update", async () => {
  const apps = [makeApplication({ id: 1, status: "saved" })];
  serveApplications(apps);
  mocks.patch.mockResolvedValue({ data: apps[0] });

  await renderPage();
  expect(byTestId("column-saved")!.textContent).toContain("Python Engineer");

  // Baseline includes the header notification bell's own applications read.
  const applicationsGets = () =>
    mocks.get.mock.calls.filter(([url]) => url === "/applications").length;
  const getsBeforeDrop = applicationsGets();

  const dataTransfer = dataTransferStub();
  await act(async () => {
    fireEvent.dragStart(byTestId("card-1")!, { dataTransfer });
    fireEvent.dragOver(byTestId("column-applied")!, { dataTransfer });
    fireEvent.drop(byTestId("column-applied")!, { dataTransfer });
    await Promise.resolve();
  });
  await flush();

  expect(mocks.patch).toHaveBeenCalledWith("/applications/1", {
    status: "applied",
  });
  // Optimistic move: the card is in the new column immediately.
  expect(byTestId("column-applied")!.textContent).toContain("Python Engineer");
  expect(byTestId("column-saved")!.textContent).not.toContain(
    "Python Engineer",
  );
  // No forced reload/flash after a successful drop.
  expect(applicationsGets()).toBe(getsBeforeDrop);
});

test("reverts a dragged card to its previous column when the update fails", async () => {
  serveApplications([makeApplication({ id: 1, status: "saved" })]);
  mocks.patch.mockRejectedValue({
    response: { status: 422, data: { detail: "Invalid application status." } },
  });

  await renderPage();

  const dataTransfer = dataTransferStub();
  await act(async () => {
    fireEvent.dragStart(byTestId("card-1")!, { dataTransfer });
    fireEvent.dragOver(byTestId("column-applied")!, { dataTransfer });
    fireEvent.drop(byTestId("column-applied")!, { dataTransfer });
    await Promise.resolve();
  });
  await flush();

  expect(mocks.patch).toHaveBeenCalledWith("/applications/1", {
    status: "applied",
  });
  expect(container.textContent).toContain("状态更新失败，请稍后重试。");
  expect(byTestId("column-saved")!.textContent).toContain("Python Engineer");
  expect(byTestId("column-applied")!.textContent).not.toContain(
    "Python Engineer",
  );
  expect(container.querySelector("img")).toBeNull();
});

test("edits notes and persists them via PATCH", async () => {
  let apps = [makeApplication({ id: 1, status: "saved", notes: "" })];
  mocks.get.mockImplementation(async (url: string) =>
    url === "/applications" ? { data: pageOf(apps) } : { data: {} },
  );
  mocks.patch.mockImplementation(
    async (_url: string, body: { notes?: string }) => {
      apps = apps.map((app) =>
        app.id === 1 && body.notes !== undefined
          ? { ...app, notes: body.notes }
          : app,
      );
      return { data: apps[0] };
    },
  );

  await renderPage();

  await act(async () => {
    fireEvent.change(byTestId<HTMLTextAreaElement>("notes-1")!, {
      target: { value: "已电话沟通，等待二面。" },
    });
    await Promise.resolve();
  });
  await act(async () => {
    byTestId<HTMLButtonElement>("save-notes-1")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.patch).toHaveBeenCalledWith("/applications/1", {
    notes: "已电话沟通，等待二面。",
  });
  expect(byTestId("notes-1")).toHaveProperty("value", "已电话沟通，等待二面。");
});

test("saves a follow-up date as an ISO datetime at 09:00 local time", async () => {
  let apps = [
    makeApplication({ id: 1, status: "saved", next_follow_up_at: null }),
  ];
  mocks.get.mockImplementation(async (url: string) =>
    url === "/applications" ? { data: pageOf(apps) } : { data: {} },
  );
  mocks.patch.mockImplementation(
    async (_url: string, body: { next_follow_up_at?: string | null }) => {
      apps = apps.map((app) =>
        app.id === 1 && "next_follow_up_at" in body
          ? { ...app, next_follow_up_at: body.next_follow_up_at ?? null }
          : app,
      );
      return { data: apps[0] };
    },
  );

  await renderPage();

  await act(async () => {
    fireEvent.change(byTestId<HTMLInputElement>("follow-up-1")!, {
      target: { value: "2030-05-20" },
    });
    await Promise.resolve();
  });
  await act(async () => {
    byTestId<HTMLButtonElement>("save-follow-up-1")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.patch).toHaveBeenCalledWith("/applications/1", {
    next_follow_up_at: new Date(2030, 4, 20, 9, 0, 0, 0).toISOString(),
  });
  // Saved locally: the upcoming cue renders without a reload.
  expect(byTestId("follow-up-upcoming-1")!.textContent).toContain(
    "跟进：2030-05-20",
  );
});

test("clearing the follow-up date sends an explicit null", async () => {
  let apps = [
    makeApplication({
      id: 1,
      status: "saved",
      next_follow_up_at: "2030-05-20T01:00:00Z",
    }),
  ];
  mocks.get.mockImplementation(async (url: string) =>
    url === "/applications" ? { data: pageOf(apps) } : { data: {} },
  );
  mocks.patch.mockImplementation(
    async (_url: string, body: { next_follow_up_at?: string | null }) => {
      apps = apps.map((app) =>
        app.id === 1 && "next_follow_up_at" in body
          ? { ...app, next_follow_up_at: body.next_follow_up_at ?? null }
          : app,
      );
      return { data: apps[0] };
    },
  );

  await renderPage();

  await act(async () => {
    fireEvent.change(byTestId<HTMLInputElement>("follow-up-1")!, {
      target: { value: "" },
    });
    await Promise.resolve();
  });
  await act(async () => {
    byTestId<HTMLButtonElement>("save-follow-up-1")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.patch).toHaveBeenCalledWith("/applications/1", {
    next_follow_up_at: null,
  });
});

test("flags an overdue follow-up and shows the upcoming date otherwise", async () => {
  serveApplications([
    makeApplication({
      id: 1,
      status: "saved",
      next_follow_up_at: "2020-01-01T01:00:00Z",
    }),
    makeApplication({
      id: 2,
      status: "saved",
      next_follow_up_at: "2030-05-20T01:00:00Z",
    }),
  ]);

  await renderPage();

  expect(byTestId("follow-up-overdue-1")).not.toBeNull();
  expect(byTestId("follow-up-overdue-1")!.textContent).toContain("已到跟进时间");
  expect(byTestId("follow-up-overdue-2")).toBeNull();
  expect(byTestId("follow-up-upcoming-2")!.textContent).toContain(
    "跟进：2030-05-20",
  );
});

test("prepares an application and shows the returned materials", async () => {
  let apps = [makeApplication({ id: 1, status: "saved" })];
  mocks.get.mockImplementation(async (url: string) =>
    url === "/applications" ? { data: pageOf(apps) } : { data: {} },
  );
  mocks.post.mockImplementation(async (url: string) => {
    if (url === "/applications/prepare") {
      apps = apps.map((app) => ({ ...app, status: "preparing" }));
      return {
        data: {
          application: apps[0],
          job_url: "https://example.com/job/1",
          materials: {
            tailored_resume: material("tailored_resume", {
              content: { summary: "面向 Acme 的定制简历摘要。" },
            }),
            greeting: material("greeting", { text: "您好，希望能进一步沟通。" }),
          },
        },
      };
    }
    return { data: {} };
  });

  await renderPage();

  await act(async () => {
    byTestId<HTMLButtonElement>("prepare-1")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.post).toHaveBeenCalledWith(
    "/applications/prepare",
    expect.objectContaining({ job_id: 1 }),
  );
  const result = byTestId("prepare-result-1");
  expect(result).not.toBeNull();
  expect(result!.textContent).toContain("您好，希望能进一步沟通。");
  expect(result!.textContent).toContain("面向 Acme 的定制简历摘要。");
  // The board is refreshed after preparing.
  expect(byTestId("column-preparing")!.textContent).toContain("Python Engineer");
});

test("renders the job link with a safe target and rel", async () => {
  serveApplications([
    makeApplication({
      id: 1,
      job: {
        id: 1,
        title: "前端工程师",
        company: "Alpha",
        city: "上海",
        url: "https://example.com/job/1",
        site: "boss",
      },
    }),
  ]);

  await renderPage();

  const link = byTestId<HTMLAnchorElement>("open-job-1");
  expect(link).not.toBeNull();
  expect(link!.getAttribute("href")).toBe("https://example.com/job/1");
  expect(link!.getAttribute("target")).toBe("_blank");
  expect((link!.getAttribute("rel") ?? "").split(/\s+/)).toContain("noopener");
});

test("never links a non-http(s) job URL", async () => {
  serveApplications([
    makeApplication({
      id: 1,
      job: {
        id: 1,
        title: "前端工程师",
        company: "Alpha",
        city: "上海",
        url: "javascript:alert(1)",
        site: "boss",
      },
    }),
  ]);

  await renderPage();

  const linkText = byTestId("open-job-1");
  expect(linkText).not.toBeNull();
  expect(linkText!.getAttribute("href")).toBeNull();
});

test("shows a safe fallback message when the board fails to load", async () => {
  mocks.get.mockRejectedValue(new Error("network <img src=x onerror=alert(1)> boom"));

  await renderPage();

  expect(container.textContent).toContain("投递看板加载失败，请刷新重试。");
  expect(container.textContent).not.toContain("boom");
  expect(container.querySelector("img")).toBeNull();
});

test("shows a safe fallback message when a status move fails", async () => {
  serveApplications([makeApplication({ id: 1, status: "saved" })]);
  mocks.patch.mockRejectedValue({
    response: { status: 422, data: { detail: "Invalid application status." } },
  });

  await renderPage();

  await act(async () => {
    fireEvent.change(byTestId<HTMLSelectElement>("status-select-1")!, {
      target: { value: "applied" },
    });
    await Promise.resolve();
  });
  await flush();

  expect(container.textContent).toContain("状态更新失败，请稍后重试。");
  expect(container.querySelector("img")).toBeNull();
});

test("renders a job title containing markup as text, never HTML", async () => {
  serveApplications([
    makeApplication({
      id: 1,
      job: {
        id: 1,
        title: "Senior <img src=x onerror=alert(1)> Engineer",
        company: "Beta",
        city: null,
        url: "https://example.com/job/1",
        site: "boss",
      },
    }),
  ]);

  await renderPage();

  expect(container.textContent).toContain(
    "Senior <img src=x onerror=alert(1)> Engineer",
  );
  expect(container.querySelector("img")).toBeNull();
});

test("exports applications as CSV/JSON through the download helper", async () => {
  serveApplications([makeApplication({ id: 1, status: "saved" })]);
  mocks.downloadExportData.mockResolvedValue("jobpilot-applications.csv");

  await renderPage();

  await act(async () => {
    byTestId<HTMLButtonElement>("export-applications-csv")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.downloadExportData).toHaveBeenCalledWith("applications", "csv");

  await act(async () => {
    byTestId<HTMLButtonElement>("export-applications-json")!.click();
    await Promise.resolve();
  });
  await flush();

  expect(mocks.downloadExportData).toHaveBeenCalledWith("applications", "json");
});
