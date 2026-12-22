/**
 * NotificationBell tests. The shared axios client is mocked by URL, so the
 * component exercises its real aggregation wiring without any network. Covers
 * the badge count, the dropdown contents, the "全部标记为已读" persistence, and
 * total-failure degradation.
 */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import NotificationBell, { SEEN_STORAGE_KEY } from "./NotificationBell";
import { NOTIFICATION_PREFS_STORAGE_KEY } from "../notifications/prefs";

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock("../api/client", () => ({
  default: { get: mocks.get },
  getStoredToken: () => null,
}));

const PAST = new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString();

/** Serve the three endpoints; every call rejects when `failAll` is set. */
function serve(failAll = false): void {
  mocks.get.mockImplementation(async (url: string) => {
    if (failAll) throw new Error("network down");
    if (url === "/site-sessions") {
      return {
        data: [{ site: "boss", status: "needs_login", last_error: null, updated_at: null }],
      };
    }
    if (url === "/crawl-tasks") {
      return {
        data: [
          {
            id: 7,
            site: "boss",
            status: "failed",
            stats: {},
            error_message: "页面结构变化",
          },
        ],
      };
    }
    if (url === "/applications") {
      return {
        data: {
          items: [
            {
              id: 42,
              job: { id: 42, title: "Python Engineer", company: "Acme" },
              next_follow_up_at: PAST,
            },
          ],
          total: 1,
          limit: 100,
          offset: 0,
        },
      };
    }
    return { data: {} };
  });
}

function renderBell() {
  return render(
    <MemoryRouter>
      <NotificationBell />
    </MemoryRouter>,
  );
}

function bellButton(): HTMLElement {
  return screen.getByTestId("notification-bell");
}

beforeEach(() => {
  mocks.get.mockReset();
});

afterEach(cleanup);

describe("NotificationBell", () => {
  it("aggregates sessions, failed tasks, and overdue follow-ups into a 3 badge", async () => {
    serve();
    renderBell();

    await waitFor(() => expect(bellButton().getAttribute("aria-label")).toBe("通知（3）"));
    expect(screen.getByTestId("notification-badge").textContent).toBe("3");
  });

  it("shows the three notification items when the dropdown opens", async () => {
    serve();
    renderBell();

    await waitFor(() => expect(bellButton().getAttribute("aria-label")).toBe("通知（3）"));
    fireEvent.click(bellButton());

    expect(screen.getByText("Boss 直聘需要登录")).toBeTruthy();
    expect(screen.getByText("爬取任务失败")).toBeTruthy();
    expect(screen.getByText("Python Engineer需要跟进")).toBeTruthy();
  });

  it("persists all keys and clears the badge when marking everything read", async () => {
    serve();
    renderBell();

    await waitFor(() => expect(bellButton().getAttribute("aria-label")).toBe("通知（3）"));
    fireEvent.click(bellButton());
    fireEvent.click(screen.getByRole("button", { name: "全部标记为已读" }));

    await waitFor(() => expect(bellButton().getAttribute("aria-label")).toBe("通知（0）"));
    expect(screen.queryByTestId("notification-badge")).toBeNull();

    const stored = JSON.parse(localStorage.getItem(SEEN_STORAGE_KEY) ?? "[]");
    expect(Array.isArray(stored)).toBe(true);
    expect(stored).toHaveLength(3);
    expect(stored).toEqual(
      expect.arrayContaining(["session:boss", "task:7:failed", "followup:42"]),
    );
  });

  it("still lists the items after reopening, with no badge", async () => {
    serve();
    renderBell();

    await waitFor(() => expect(bellButton().getAttribute("aria-label")).toBe("通知（3）"));
    fireEvent.click(bellButton());
    fireEvent.click(screen.getByRole("button", { name: "全部标记为已读" }));

    // Close, then reopen the panel.
    fireEvent.click(bellButton());
    fireEvent.click(bellButton());

    expect(screen.getByText("Boss 直聘需要登录")).toBeTruthy();
    expect(screen.getByText("爬取任务失败")).toBeTruthy();
    expect(screen.getByText("Python Engineer需要跟进")).toBeTruthy();
    expect(bellButton().getAttribute("aria-label")).toBe("通知（0）");
    expect(screen.queryByTestId("notification-badge")).toBeNull();
  });

  it("degrades silently to no badge when every API fails", async () => {
    serve(true);
    renderBell();

    await waitFor(() => expect(bellButton().getAttribute("aria-label")).toBe("通知（0）"));
    expect(screen.queryByTestId("notification-badge")).toBeNull();

    fireEvent.click(bellButton());
    expect(screen.getByText("暂无通知")).toBeTruthy();
  });

  it("excludes disabled follow-up items from the badge and list", async () => {
    localStorage.setItem(
      NOTIFICATION_PREFS_STORAGE_KEY,
      JSON.stringify({ followups: false }),
    );
    serve();
    renderBell();

    await waitFor(() => expect(bellButton().getAttribute("aria-label")).toBe("通知（2）"));
    expect(screen.getByTestId("notification-badge").textContent).toBe("2");

    fireEvent.click(bellButton());
    expect(screen.getByText("Boss 直聘需要登录")).toBeTruthy();
    expect(screen.getByText("爬取任务失败")).toBeTruthy();
    expect(screen.queryByText("Python Engineer需要跟进")).toBeNull();
  });

  it("suppresses the badge during quiet hours but still lists items", async () => {
    localStorage.setItem(
      NOTIFICATION_PREFS_STORAGE_KEY,
      JSON.stringify({
        quietHoursEnabled: true,
        quietStart: "00:00",
        quietEnd: "23:59",
      }),
    );
    serve();
    renderBell();

    fireEvent.click(bellButton());
    await waitFor(() => expect(screen.getByText("Boss 直聘需要登录")).toBeTruthy());

    // Badge is suppressed while items remain available in the dropdown.
    expect(bellButton().getAttribute("aria-label")).toBe("通知");
    expect(screen.queryByTestId("notification-badge")).toBeNull();
    expect(screen.getByText("爬取任务失败")).toBeTruthy();
    expect(screen.getByText("Python Engineer需要跟进")).toBeTruthy();
    expect(screen.getByText("免打扰中")).toBeTruthy();
  });
});
