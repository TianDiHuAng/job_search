/**
 * WorkspaceOverview tests. The shared axios client is mocked, so the component
 * exercises its real paginated-client wiring without any network. Each stat
 * tile and the "建议下一步" suggestion are asserted against the mocked totals,
 * and an intentionally failing call must degrade to "—" without crashing.
 */

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import WorkspaceOverview from "./WorkspaceOverview";

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock("../api/client", () => ({
  default: { get: mocks.get },
  getStoredToken: () => null,
}));

function page(total: number, items: unknown[] = []) {
  return { items, total, limit: 100, offset: 0 };
}

interface ServeData {
  jobs?: number;
  matches?: number;
  applications?: number;
  applicationItems?: unknown[];
  sessions?: { site: string; status: string; last_error: string | null; updated_at: string | null }[];
}

/** Serve the four overview endpoints; `fail` lists URLs that reject. */
function serve(data: ServeData = {}, fail: string[] = []): void {
  mocks.get.mockImplementation(async (url: string) => {
    if (fail.includes(url)) {
      throw new Error("network down");
    }
    if (url === "/jobs") return { data: page(data.jobs ?? 0) };
    if (url === "/matches") return { data: page(data.matches ?? 0) };
    if (url === "/applications") {
      const items = data.applicationItems ?? [];
      return {
        data: page(data.applications ?? items.length, items),
      };
    }
    if (url === "/site-sessions") {
      return {
        data: data.sessions ?? [
          { site: "boss", status: "ready", last_error: null, updated_at: null },
        ],
      };
    }
    return { data: {} };
  });
}

function renderOverview(resumeCount: number | null, onCreateResume?: () => void) {
  return render(
    <MemoryRouter>
      <WorkspaceOverview resumeCount={resumeCount} onCreateResume={onCreateResume} />
    </MemoryRouter>,
  );
}

async function statValue(key: string): Promise<string> {
  return (await screen.findByTestId(`stat-${key}-value`)).textContent ?? "";
}

async function nextStepText(): Promise<string> {
  return (await screen.findByTestId("next-step")).textContent ?? "";
}

beforeEach(() => {
  mocks.get.mockReset();
});

afterEach(cleanup);

describe("WorkspaceOverview", () => {
  it("renders the four tiles with totals from the paginated responses", async () => {
    serve({ jobs: 12, matches: 7, applications: 3 });
    renderOverview(5);

    expect(await statValue("resume")).toBe("5");
    expect(await statValue("jobs")).toBe("12");
    expect(await statValue("matches")).toBe("7");
    expect(await statValue("applications")).toBe("3");

    // All-positive totals fall through to the ongoing-follow-up suggestion.
    expect(await nextStepText()).toBe("继续保持跟进");
  });

  it("points new users at creating their first resume", async () => {
    serve({ jobs: 0, matches: 0, applications: 0, sessions: [] });
    const onCreateResume = vi.fn();
    renderOverview(0, onCreateResume);

    expect(await nextStepText()).toBe("创建第一份简历");
    fireEvent.click(screen.getByRole("button", { name: /创建简历/ }));
    expect(onCreateResume).toHaveBeenCalledTimes(1);
  });

  it("suggests logging into a site when no session is ready", async () => {
    serve({
      jobs: 4,
      matches: 2,
      applications: 1,
      sessions: [
        { site: "boss", status: "needs_login", last_error: null, updated_at: null },
      ],
    });
    renderOverview(2);

    expect(await nextStepText()).toBe("登录站点并抓取岗位");
  });

  it("suggests crawling jobs when the pool is empty", async () => {
    serve({ jobs: 0, matches: 0, applications: 0 });
    renderOverview(2);

    expect(await nextStepText()).toBe("开始抓取岗位");
  });

  it("suggests batch matching when there are no matches yet", async () => {
    serve({ jobs: 6, matches: 0, applications: 0 });
    renderOverview(2);

    expect(await nextStepText()).toBe("去岗位池批量匹配");
  });

  it("suggests preparing the first application when nothing is tracked", async () => {
    serve({ jobs: 6, matches: 4, applications: 0 });
    renderOverview(2);

    expect(await nextStepText()).toBe("准备投递第一份申请");
  });

  it("degrades a failed call to an em dash without crashing", async () => {
    serve({ jobs: 12, matches: 7, applications: 3 }, ["/jobs"]);
    renderOverview(5);

    expect(await statValue("resume")).toBe("5");
    expect(await statValue("jobs")).toBe("—");
    expect(await statValue("matches")).toBe("7");
    expect(await statValue("applications")).toBe("3");
    // The callout still renders and the page did not error out.
    expect(await nextStepText()).toBeTruthy();
  });

  it("shows a follow-up reminder when a tracked application is due", async () => {
    const past = new Date();
    past.setDate(past.getDate() - 3);
    const future = new Date();
    future.setDate(future.getDate() + 5);

    serve({
      jobs: 5,
      matches: 3,
      applications: 2,
      applicationItems: [
        { id: 1, next_follow_up_at: past.toISOString() },
        { id: 2, next_follow_up_at: future.toISOString() },
      ],
    });
    renderOverview(2);

    const reminderText = await screen.findByTestId("follow-up-reminder-text");
    expect(reminderText.textContent).toContain("有 1 个投递需要跟进");
    const cta = screen.getByTestId("follow-up-reminder-cta");
    expect(cta.getAttribute("href")).toBe("/applications");
    expect(cta.textContent).toContain("查看投递看板");
  });

  it("hides the follow-up reminder when nothing is due", async () => {
    const future = new Date();
    future.setDate(future.getDate() + 5);
    serve({
      jobs: 5,
      matches: 3,
      applications: 1,
      applicationItems: [{ id: 1, next_follow_up_at: future.toISOString() }],
    });
    renderOverview(2);

    expect(await statValue("applications")).toBe("1");
    expect(screen.queryByTestId("follow-up-reminder")).toBeNull();
  });
});
