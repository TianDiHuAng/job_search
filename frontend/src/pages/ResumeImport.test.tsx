import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { fireEvent } from "@testing-library/react";

import type { ResumeData } from "../types/resume";
import ResumeList from "./ResumeList";

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  logout: vi.fn(),
}));

vi.mock("../api/client", () => ({
  default: { get: mocks.get, post: mocks.post },
}));

vi.mock("../auth/AuthContext", () => ({
  useAuth: () => ({ user: { email: "user@example.com" }, logout: mocks.logout }),
}));

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const PARSED_DATA: ResumeData = {
  basics: {
    name: "张三",
    headline: "产品经理",
    email: "zhang@example.com",
    phone: "",
    location: "上海",
  },
  summary: "五年产品经验",
  work: [{ name: "示例公司", position: "产品经理" }],
  education: [{ institution: "示例大学" }],
  projects: [],
  skills: [{ name: "产品规划" }, { name: "数据分析" }],
  awards: [],
  languages: [],
};

let container: HTMLDivElement;
let root: Root;

function textInput(placeholder: string): HTMLInputElement {
  const input = container.querySelector<HTMLInputElement>(`input[placeholder="${placeholder}"]`);
  if (!input) throw new Error(`找不到输入框：${placeholder}`);
  return input;
}

function textArea(placeholder: string): HTMLTextAreaElement {
  const area = container.querySelector<HTMLTextAreaElement>(`textarea[placeholder="${placeholder}"]`);
  if (!area) throw new Error(`找不到文本域：${placeholder}`);
  return area;
}

function button(text: string): HTMLButtonElement {
  const result = Array.from(container.querySelectorAll("button")).find((item) => item.textContent === text);
  if (!result) throw new Error(`找不到按钮：${text}`);
  return result;
}

function RouteLocation() {
  const location = useLocation();
  return <span data-testid="route-location">{location.pathname}</span>;
}

async function renderResumeList(): Promise<void> {
  await act(async () => {
    root.render(
      <MemoryRouter initialEntries={["/"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route path="/" element={<ResumeList />} />
          <Route path="/resumes/:id" element={<RouteLocation />} />
        </Routes>
      </MemoryRouter>,
    );
    await Promise.resolve();
  });
}

async function selectFile(file = new File(["resume text"], "resume.txt", { type: "text/plain" })) {
  const input = container.querySelector<HTMLInputElement>('input[type="file"]');
  if (!input) throw new Error("找不到文件选择器");
  await act(async () => {
    fireEvent.change(input, { target: { files: [file] } });
    await Promise.resolve();
  });
  return file;
}

async function parseSelectedFile(file: File) {
  mocks.post.mockResolvedValueOnce({ data: { name: "张三", data: PARSED_DATA, warnings: ["工作经历日期不完整"] } });
  await act(async () => {
    button("开始解析").click();
    await Promise.resolve();
    await Promise.resolve();
  });
  expect(mocks.post).toHaveBeenCalledWith(
    "/resume-parser/parse",
    expect.any(FormData),
    { headers: { "Content-Type": "multipart/form-data" } },
  );
  const formData = mocks.post.mock.calls[mocks.post.mock.calls.length - 1]?.[1] as FormData;
  expect(formData.get("file")).toBe(file);
}

beforeEach(() => {
  mocks.get.mockReset().mockResolvedValue({ data: [] });
  mocks.post.mockReset();
  mocks.logout.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

test("selects a supported file, parses it, and previews extracted resume details", async () => {
  await renderResumeList();
  expect(container.textContent).toContain("PDF、DOCX、MD、TXT");
  expect(container.textContent).toContain("10 MiB");

  const file = await selectFile();
  await parseSelectedFile(file);

  expect(textInput("姓名").value).toBe("张三");
  expect(textInput("邮箱").value).toBe("zhang@example.com");
  expect(container.textContent).toContain("工作经历：1");
  expect(container.textContent).toContain("教育经历：1");
  expect(container.textContent).toContain("技能：2");
  expect(container.textContent).toContain("工作经历日期不完整");
  expect(container.textContent).toContain("1 条提示");
});

test("edits the proposed name then confirms creation and navigates to the editor", async () => {
  await renderResumeList();
  const file = await selectFile();
  await parseSelectedFile(file);
  act(() => fireEvent.change(textInput("简历名称"), { target: { value: "张三-产品简历" } }));
  mocks.post.mockResolvedValueOnce({ data: { id: 42 } });

  await act(async () => {
    button("确认创建").click();
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(mocks.post).toHaveBeenLastCalledWith("/resumes", { name: "张三-产品简历", data: PARSED_DATA });
  expect(container.querySelector('[data-testid="route-location"]')?.textContent).toBe("/resumes/42");
});

test("cancel clears the preview without creating a resume", async () => {
  await renderResumeList();
  const file = await selectFile();
  await parseSelectedFile(file);

  await act(async () => {
    button("取消").click();
    await Promise.resolve();
  });

  expect(container.textContent).not.toContain("工作经历日期不完整");
  expect(container.textContent).not.toContain("确认创建");
  expect(mocks.post).toHaveBeenCalledTimes(1);
});

test("shows the parse error returned by the server", async () => {
  await renderResumeList();
  await selectFile();
  mocks.post.mockRejectedValueOnce({ response: { data: { detail: "文件内容无法读取，请确认文件未损坏。" } } });

  await act(async () => {
    button("开始解析").click();
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(container.querySelector('[role="alert"]')?.textContent).toContain("文件内容无法读取，请确认文件未损坏。");
});

const FULL_DATA: ResumeData = {
  basics: {
    name: "李四",
    headline: "前端工程师",
    email: "li@example.com",
    phone: "13800000000",
    location: "北京",
  },
  summary: "三年前端经验",
  work: [{ name: "示例公司", position: "前端工程师" }],
  education: [{ institution: "示例大学" }],
  projects: [],
  skills: [{ name: "React" }, { name: "TypeScript" }],
  awards: [],
  languages: [],
};

const PARTIAL_DATA: ResumeData = {
  basics: {
    name: "王五",
    headline: "",
    email: "",
    phone: "",
    location: "",
  },
  summary: "",
  work: [],
  education: [],
  projects: [],
  skills: [],
  awards: [],
  languages: [],
};

async function parseWith(data: ResumeData, warnings: string[]) {
  mocks.post.mockResolvedValueOnce({ data: { name: data.basics.name || "候选人", data, warnings } });
  await act(async () => {
    button("开始解析").click();
    await Promise.resolve();
    await Promise.resolve();
  });
}

test("full data scores 100 with a green bar and no missing chips", async () => {
  await renderResumeList();
  await selectFile();
  await parseWith(FULL_DATA, []);

  expect(container.querySelector('[data-testid="parse-quality-score"]')?.textContent).toBe("100");
  const fill = container.querySelector('[data-testid="parse-quality-fill"]');
  expect(fill?.className).toContain("bg-success");
  expect(container.querySelector('[data-testid="parse-quality-missing"]')).toBeNull();
  expect(container.textContent).not.toContain("缺失字段");
});

test("partial data scores lower and lists the missing fields", async () => {
  await renderResumeList();
  await selectFile();
  await parseWith(PARTIAL_DATA, []);

  const score = Number(container.querySelector('[data-testid="parse-quality-score"]')?.textContent);
  expect(score).toBeLessThan(100);
  const fill = container.querySelector('[data-testid="parse-quality-fill"]');
  expect(fill?.className).toContain("bg-danger");

  const missing = container.querySelector('[data-testid="parse-quality-missing"]');
  expect(missing?.textContent).toContain("求职意向");
  expect(missing?.textContent).toContain("邮箱");
  expect(missing?.textContent).toContain("电话");
  expect(missing?.textContent).toContain("所在地");
  expect(missing?.textContent).toContain("个人简介");
  expect(missing?.textContent).toContain("工作经历");
  expect(missing?.textContent).toContain("教育经历");
  expect(missing?.textContent).toContain("技能");
  expect(missing?.textContent).not.toContain("姓名");
});

test("editing the 姓名 field updates the confirm payload", async () => {
  await renderResumeList();
  await selectFile();
  await parseWith(PARSED_DATA, ["工作经历日期不完整"]);

  act(() => fireEvent.change(textInput("姓名"), { target: { value: "张三丰" } }));
  expect(textInput("姓名").value).toBe("张三丰");
  expect(textArea("个人简介").value).toBe("五年产品经验");

  mocks.post.mockResolvedValueOnce({ data: { id: 7 } });
  await act(async () => {
    button("确认创建").click();
    await Promise.resolve();
    await Promise.resolve();
  });

  expect(mocks.post).toHaveBeenLastCalledWith("/resumes", {
    name: "张三",
    data: { ...PARSED_DATA, basics: { ...PARSED_DATA.basics, name: "张三丰" } },
  });
  expect(container.querySelector('[data-testid="route-location"]')?.textContent).toBe("/resumes/7");
});
