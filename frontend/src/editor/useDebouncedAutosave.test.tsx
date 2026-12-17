/**
 * Contract of the concurrency-safe autosave hook:
 * - keystrokes are coalesced into one PATCH after an 800ms quiet period;
 * - every save sends the *complete* document plus the base `updated_at`;
 * - a 409 (stale base) stops autosaving until the document is reloaded;
 * - the token returned by a save becomes the base of the next one;
 * - a change that lands while a save is in flight is sent only afterwards.
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { ResumeData } from "../types/resume";
import {
  AUTOSAVE_DELAY_MS,
  useDebouncedAutosave,
  type DebouncedAutosave,
  type PersistResume,
} from "./useDebouncedAutosave";

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const FULL_DATA: ResumeData = {
  basics: {
    name: "张三",
    headline: "AI 工程师",
    email: "zhangsan@example.com",
    phone: "138-0000-0000",
    location: "上海",
  },
  summary: "简介",
  work: [{ name: "ACME", position: "算法", summary: "做过扩散模型", highlights: ["提升 20%"] }],
  education: [],
  projects: [],
  skills: [],
  awards: [],
  languages: [],
};

const STALE_CONFLICT = { isAxiosError: true, response: { status: 409 } };

let latest: DebouncedAutosave | null = null;
let container: HTMLDivElement;
let root: Root;

function Harness({ persist }: { persist: PersistResume }) {
  latest = useDebouncedAutosave(persist);
  return null;
}

function renderHarness(persist: PersistResume): void {
  act(() => {
    root.render(<Harness persist={persist} />);
  });
}

async function advance(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  latest = null;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => {
    root.unmount();
  });
  container.remove();
  latest = null;
  vi.useRealTimers();
});

test("coalesces edits and sends the full document with the loaded base", async () => {
  const persist = vi.fn<PersistResume>(async () => "2026-01-01T00:00:01Z");
  renderHarness(persist);
  act(() => latest!.reset("2026-01-01T00:00:00Z"));

  act(() => latest!.enqueue(FULL_DATA));
  act(() => latest!.enqueue({ ...FULL_DATA, summary: "改过的简介" }));

  expect(persist).not.toHaveBeenCalled();
  await advance(AUTOSAVE_DELAY_MS - 1);
  expect(persist).not.toHaveBeenCalled();

  await advance(1);
  expect(persist).toHaveBeenCalledTimes(1);
  expect(persist).toHaveBeenCalledWith(
    { ...FULL_DATA, summary: "改过的简介" },
    "2026-01-01T00:00:00Z",
  );
  expect(latest!.status).toBe("saved");
});

test("a 409 halts autosave until the document is reloaded", async () => {
  const persist = vi
    .fn<PersistResume>()
    .mockRejectedValueOnce(STALE_CONFLICT)
    .mockResolvedValue("2026-01-01T00:00:09Z");
  renderHarness(persist);
  act(() => latest!.reset("2026-01-01T00:00:00Z"));

  act(() => latest!.enqueue(FULL_DATA));
  await advance(AUTOSAVE_DELAY_MS);
  expect(latest!.status).toBe("conflict");

  // 冲突后继续输入不会再用过期令牌覆盖服务器内容。
  act(() => latest!.enqueue({ ...FULL_DATA, summary: "冲突后继续编辑" }));
  await advance(AUTOSAVE_DELAY_MS * 2);
  expect(persist).toHaveBeenCalledTimes(1);

  // 重新加载文档（拿到新令牌）后自动保存恢复。
  act(() => latest!.reset("2026-01-01T00:00:09Z"));
  act(() => latest!.enqueue({ ...FULL_DATA, summary: "重新加载后" }));
  await advance(AUTOSAVE_DELAY_MS);
  expect(persist).toHaveBeenCalledTimes(2);
  expect(persist.mock.calls[1][1]).toBe("2026-01-01T00:00:09Z");
  expect(latest!.status).toBe("saved");
});

test("the next save uses the updated_at returned by the previous save", async () => {
  const persist = vi
    .fn<PersistResume>()
    .mockResolvedValueOnce("2026-01-01T00:00:05Z")
    .mockResolvedValueOnce("2026-01-01T00:00:06Z");
  renderHarness(persist);
  act(() => latest!.reset("2026-01-01T00:00:00Z"));

  act(() => latest!.enqueue(FULL_DATA));
  await advance(AUTOSAVE_DELAY_MS);
  act(() => latest!.enqueue({ ...FULL_DATA, summary: "第二次" }));
  await advance(AUTOSAVE_DELAY_MS);

  expect(persist).toHaveBeenCalledTimes(2);
  expect(persist.mock.calls[1][1]).toBe("2026-01-01T00:00:05Z");
});

test("an edit made during an in-flight save is sent after it settles", async () => {
  let resolveFirst: (token: string) => void = () => {};
  const persist = vi
    .fn<PersistResume>()
    .mockImplementationOnce(
      () => new Promise<string>((resolve) => {
        resolveFirst = resolve;
      }),
    )
    .mockResolvedValueOnce("2026-01-01T00:00:08Z");
  renderHarness(persist);
  act(() => latest!.reset("2026-01-01T00:00:00Z"));

  act(() => latest!.enqueue(FULL_DATA));
  await advance(AUTOSAVE_DELAY_MS);
  expect(persist).toHaveBeenCalledTimes(1);

  act(() => latest!.enqueue({ ...FULL_DATA, summary: "飞行中修改" }));
  await advance(AUTOSAVE_DELAY_MS);
  expect(persist).toHaveBeenCalledTimes(1); // 串行化：仍在等待第一次保存

  await act(async () => {
    resolveFirst("2026-01-01T00:00:07Z");
    await Promise.resolve();
  });
  await advance(AUTOSAVE_DELAY_MS);

  expect(persist).toHaveBeenCalledTimes(2);
  expect(persist.mock.calls[1][0]).toEqual({ ...FULL_DATA, summary: "飞行中修改" });
  expect(persist.mock.calls[1][1]).toBe("2026-01-01T00:00:07Z");
});

test("reloading during an in-flight save drops the old document's token", async () => {
  let resolveFirst: (token: string) => void = () => {};
  const persist = vi
    .fn<PersistResume>()
    .mockImplementationOnce(
      () => new Promise<string>((resolve) => {
        resolveFirst = resolve;
      }),
    )
    .mockResolvedValueOnce("2026-01-01T00:00:11Z");
  renderHarness(persist);
  act(() => latest!.reset("2026-01-01T00:00:00Z"));

  act(() => latest!.enqueue(FULL_DATA));
  await advance(AUTOSAVE_DELAY_MS);
  expect(persist).toHaveBeenCalledTimes(1);

  // 文档被重新加载：迟到的旧保存不得把它的旧令牌写给新文档。
  act(() => latest!.reset("2026-01-01T00:00:10Z"));
  await act(async () => {
    resolveFirst("2026-01-01T00:00:07Z");
    await Promise.resolve();
  });

  act(() => latest!.enqueue({ ...FULL_DATA, summary: "刷新后" }));
  await advance(AUTOSAVE_DELAY_MS);

  expect(persist).toHaveBeenCalledTimes(2);
  expect(persist.mock.calls[1][1]).toBe("2026-01-01T00:00:10Z");
});