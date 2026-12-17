/**
 * Page-level wiring for the resume editor: load by id, autosave the complete
 * document with the loaded token, and lock the form behind the 409 notice.
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { ResumeData } from "../types/resume";
import ResumeEditor from "./ResumeEditor";

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  patch: vi.fn(),
}));

vi.mock("../api/client", () => ({
  default: { get: mocks.get, patch: mocks.patch },
  downloadResume: vi.fn(),
}));

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const EDITOR_DATA: ResumeData = {
  basics: {
    name: "张三",
    headline: "AI 工程师",
    email: "",
    phone: "",
    location: "上海",
  },
  summary: "简介",
  work: [{ name: "ACME", position: "算法", highlights: ["提升 20%"] }],
  education: [],
  projects: [],
  skills: [],
  awards: [],
  languages: [],
};

const LOADED_RESUME = {
  id: 1,
  name: "我的简历",
  template_id: "ats-single",
  theme: {},
  is_default: false,
  data: EDITOR_DATA,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

const STALE_CONFLICT = { isAxiosError: true, response: { status: 409 } };

let container: HTMLDivElement;
let root: Root;

function setNativeValue(input: HTMLInputElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    "value",
  )?.set;
  setter?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

function nameInput(): HTMLInputElement {
  const input = container.querySelector<HTMLInputElement>('input[placeholder="张三"]');
  if (!input) {
    throw new Error("找不到姓名输入框");
  }
  return input;
}

async function renderEditor(): Promise<void> {
  await act(async () => {
    root.render(
      <MemoryRouter
        initialEntries={["/resumes/1"]}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <Routes>
          <Route path="/resumes/:id" element={<ResumeEditor />} />
        </Routes>
      </MemoryRouter>,
    );
    await Promise.resolve();
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

async function flushDebounce(): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(800);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  mocks.get.mockReset();
  mocks.patch.mockReset();
  mocks.get.mockResolvedValue({ data: LOADED_RESUME });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => {
    root.unmount();
  });
  container.remove();
  vi.useRealTimers();
});

test("loads the document and autosaves every section with the base token", async () => {
  mocks.patch.mockResolvedValue({
    data: { ...LOADED_RESUME, updated_at: "2026-01-01T00:00:01Z" },
  });
  await renderEditor();

  expect(mocks.get).toHaveBeenCalledWith("/resumes/1");
  expect(container.textContent).toContain("基本信息");
  expect(container.textContent).toContain("工作经历");
  expect(container.textContent).toContain("预览");
  expect(nameInput().value).toBe("张三");

  act(() => {
    setNativeValue(nameInput(), "李四");
  });
  expect(mocks.patch).not.toHaveBeenCalled();

  await flushDebounce();

  expect(mocks.patch).toHaveBeenCalledTimes(1);
  const [url, body] = mocks.patch.mock.calls[0] as [
    string,
    { data: ResumeData; base_updated_at: string },
  ];
  expect(url).toBe("/resumes/1");
  expect(body.base_updated_at).toBe("2026-01-01T00:00:00Z");
  // Full-replace contract: untouched sections travel with the edit.
  expect(body.data.basics.name).toBe("李四");
  expect(body.data.summary).toBe("简介");
  expect(body.data.work).toEqual(EDITOR_DATA.work);
  expect(body.data.languages).toEqual([]);
  expect(container.textContent).toContain("已保存");
});

test("a 409 shows the Chinese notice and stops autosaving until reload", async () => {
  mocks.patch.mockRejectedValue(STALE_CONFLICT);
  await renderEditor();

  act(() => {
    setNativeValue(nameInput(), "李四");
  });
  await flushDebounce();

  expect(mocks.patch).toHaveBeenCalledTimes(1);
  expect(container.textContent).toContain("内容已更新，请刷新");
  expect(container.querySelector('[role="alert"]')).not.toBeNull();
  expect(nameInput().disabled).toBe(true);

  // 冲突后自动保存保持暂停：再等几个防抖周期也不会再发请求。
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2400);
  });
  expect(mocks.patch).toHaveBeenCalledTimes(1);
});
