import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";

import type { ResumeData } from "../types/resume";
import { ATSSingle } from "./ATSSingle";
import { ModernTwo } from "./ModernTwo";
import { renderTemplate } from "./index";

afterEach(cleanup);

const SAMPLE: ResumeData = {
  basics: {
    name: "张三",
    headline: "AI 工程师 🚀",
    email: "zhangsan@example.com",
    phone: "138-0000-0000",
    location: "上海",
  },
  summary: "简介",
  work: [
    {
      name: "ACME",
      position: "算法",
      summary: "做过扩散模型",
      highlights: ["提升 20%"],
    },
  ],
  education: [],
  projects: [],
  skills: [],
  awards: [],
  languages: [],
};

const EMPTY: ResumeData = {
  basics: { name: "", headline: "", email: "", phone: "", location: "" },
  summary: "",
  work: [],
  education: [],
  projects: [],
  skills: [],
  awards: [],
  languages: [],
};

test("renders the name and a work highlight", () => {
  render(<ATSSingle data={SAMPLE} />);
  expect(screen.getByText("张三")).toBeTruthy();
  expect(screen.getByText("提升 20%")).toBeTruthy();
});

test("keeps CJK and emoji intact", () => {
  render(<ATSSingle data={SAMPLE} />);
  expect(screen.getByText("AI 工程师 🚀")).toBeTruthy();
});

test("renders empty default data without throwing and shows a placeholder", () => {
  expect(() => render(<ATSSingle data={EMPTY} />)).not.toThrow();
  // An all-empty document still shows a safe placeholder instead of crashing.
  expect(screen.getByText("你的姓名")).toBeTruthy();
});

test("the modern two-column template also renders the same data", () => {
  render(<ModernTwo data={SAMPLE} />);
  expect(screen.getByText("张三")).toBeTruthy();
  expect(screen.getByText("提升 20%")).toBeTruthy();
});

test("renderTemplate falls back to ats-single for an unknown id", () => {
  render(<>{renderTemplate("does-not-exist", SAMPLE)}</>);
  expect(screen.getByText("张三")).toBeTruthy();
});

test.each(["constructor", "toString", "__proto__"])(
  "renderTemplate falls back for prototype-inherited id %s",
  (id) => {
    render(<>{renderTemplate(id, SAMPLE)}</>);
    expect(screen.getByText("张三")).toBeTruthy();
  },
);
