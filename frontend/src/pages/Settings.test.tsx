/**
 * Settings page wiring: load the masked LLM config, save without clobbering the
 * stored key, and surface the connectivity probe result.
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import Settings from "./Settings";
import { NOTIFICATION_PREFS_STORAGE_KEY } from "../notifications/prefs";

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
}));

vi.mock("../api/client", () => ({
  default: { get: mocks.get, put: mocks.put, post: mocks.post },
}));

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const LOADED = {
  base_url: "https://api.deepseek.com",
  model: "deepseek-chat",
  api_key_masked: "sk-***abcd",
  has_key: true,
};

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

function field(placeholder: string): HTMLInputElement {
  const input = container.querySelector<HTMLInputElement>(
    `input[placeholder="${placeholder}"]`,
  );
  if (!input) {
    throw new Error(`找不到输入框：${placeholder}`);
  }
  return input;
}

function buttonByText(text: string): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll("button")).find(
    (element) => element.textContent === text,
  );
  if (!button) {
    throw new Error(`找不到按钮：${text}`);
  }
  return button;
}

async function renderSettings(): Promise<void> {
  await act(async () => {
    root.render(
      <MemoryRouter
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <Settings />
      </MemoryRouter>,
    );
    await Promise.resolve();
  });
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

beforeEach(() => {
  mocks.get.mockReset();
  mocks.put.mockReset();
  mocks.post.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => {
    root.unmount();
  });
  container.remove();
});

test("loads masked config and saves while keeping the stored key", async () => {
  mocks.get.mockResolvedValue({ data: LOADED });
  mocks.put.mockResolvedValue({ data: LOADED });

  await renderSettings();

  expect(mocks.get).toHaveBeenCalledWith("/settings/llm");
  expect(field("deepseek-chat").value).toBe("deepseek-chat");
  expect(field("https://api.deepseek.com").value).toBe(
    "https://api.deepseek.com",
  );
  expect(container.textContent).toContain("sk-***abcd");

  act(() => {
    setNativeValue(field("deepseek-chat"), "deepseek-reasoner");
  });
  await act(async () => {
    buttonByText("保存").click();
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(mocks.put).toHaveBeenCalledTimes(1);
  const [url, body] = mocks.put.mock.calls[0] as [
    string,
    { base_url: string; model: string; api_key?: string },
  ];
  expect(url).toBe("/settings/llm");
  expect(body.base_url).toBe("https://api.deepseek.com");
  expect(body.model).toBe("deepseek-reasoner");
  // A blank key field must omit api_key so the server keeps the stored secret.
  expect(body.api_key).toBeUndefined();
  expect(container.textContent).toContain("已保存");
});

test("测试连接 posts the current config and shows the result message", async () => {
  mocks.get.mockResolvedValue({ data: LOADED });
  mocks.post.mockResolvedValue({ data: { ok: true, message: "连接成功" } });

  await renderSettings();
  await act(async () => {
    buttonByText("测试连接").click();
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(mocks.post).toHaveBeenCalledWith("/settings/llm/check", {
    base_url: "https://api.deepseek.com",
    model: "deepseek-chat",
  });
  expect(container.textContent).toContain("连接成功");
});

function storedPrefs(): Record<string, unknown> | null {
  const raw = localStorage.getItem(NOTIFICATION_PREFS_STORAGE_KEY);
  return raw ? (JSON.parse(raw) as Record<string, unknown>) : null;
}

test("toggling 跟进提醒 persists to localStorage immediately", async () => {
  mocks.get.mockResolvedValue({ data: LOADED });
  await renderSettings();

  const followups = container.querySelector<HTMLInputElement>(
    '[data-testid="pref-followups"]',
  );
  expect(followups).not.toBeNull();
  expect(followups!.checked).toBe(true);

  await act(async () => {
    followups!.click();
    await Promise.resolve();
  });

  const saved = storedPrefs();
  expect(saved?.followups).toBe(false);
  expect(saved?.sessions).toBe(true);
  expect(saved?.tasks).toBe(true);
});

test("enabling quiet hours and editing times persists to localStorage", async () => {
  mocks.get.mockResolvedValue({ data: LOADED });
  await renderSettings();

  const quiet = container.querySelector<HTMLInputElement>('[data-testid="pref-quiet"]');
  const start = container.querySelector<HTMLInputElement>('[data-testid="quiet-start"]');
  const end = container.querySelector<HTMLInputElement>('[data-testid="quiet-end"]');
  expect(quiet).not.toBeNull();
  expect(start).not.toBeNull();
  expect(end).not.toBeNull();

  // Time inputs stay disabled until quiet hours are enabled.
  expect(start!.disabled).toBe(true);
  expect(end!.disabled).toBe(true);

  await act(async () => {
    quiet!.click();
    await Promise.resolve();
  });
  expect(start!.disabled).toBe(false);
  expect(end!.disabled).toBe(false);

  await act(async () => {
    setNativeValue(start!, "23:30");
    setNativeValue(end!, "07:15");
    await Promise.resolve();
  });

  const saved = storedPrefs();
  expect(saved?.quietHoursEnabled).toBe(true);
  expect(saved?.quietStart).toBe("23:30");
  expect(saved?.quietEnd).toBe("07:15");
});
