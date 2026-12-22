import { beforeEach, expect, test, vi } from "vitest";

const hoisted = vi.hoisted(() => ({ get: vi.fn() }));

// Mock axios so importing ./client never performs real I/O and the shared
// `api` instance records calls against our spy.
vi.mock("axios", () => ({
  default: {
    create: () => ({
      get: hoisted.get,
      post: vi.fn(),
      put: vi.fn(),
      patch: vi.fn(),
      interceptors: {
        request: { use: vi.fn() },
        response: { use: vi.fn() },
      },
    }),
    isAxiosError: () => false,
  },
}));

import {
  downloadExportData,
  downloadMatchReport,
  downloadResume,
  filenameFromDisposition,
} from "./client";

beforeEach(() => {
  hoisted.get.mockReset();
});

test("filenameFromDisposition parses quoted and unquoted filenames", () => {
  expect(
    filenameFromDisposition('attachment; filename="resume-3.docx"', "fallback"),
  ).toBe("resume-3.docx");
  expect(
    filenameFromDisposition("attachment; filename=resume-3.md", "fallback"),
  ).toBe("resume-3.md");
  expect(filenameFromDisposition(undefined, "fallback")).toBe("fallback");
});

test("downloadResume fetches an authenticated blob and triggers a download", async () => {
  const blob = new Blob(["data"], { type: "application/pdf" });
  hoisted.get.mockResolvedValue({
    data: blob,
    headers: { "content-disposition": 'attachment; filename="resume-7.pdf"' },
  });

  const createObjectURL = vi.fn(() => "blob:mock");
  const revokeObjectURL = vi.fn();
  (URL as unknown as { createObjectURL: unknown }).createObjectURL = createObjectURL;
  (URL as unknown as { revokeObjectURL: unknown }).revokeObjectURL = revokeObjectURL;
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});

  const name = await downloadResume(7, "pdf");

  expect(hoisted.get).toHaveBeenCalledWith("/export/resume/7.pdf", {
    responseType: "blob",
  });
  expect(name).toBe("resume-7.pdf");
  expect(createObjectURL).toHaveBeenCalledWith(blob);
  expect(click).toHaveBeenCalledTimes(1);
  expect(revokeObjectURL).toHaveBeenCalledWith("blob:mock");

  click.mockRestore();
});

test("downloadExportData fetches a blob and returns the disposition filename", async () => {
  const blob = new Blob(["id,title\n1,Engineer\n"], { type: "text/csv" });
  hoisted.get.mockResolvedValue({
    data: blob,
    headers: {
      "content-disposition": 'attachment; filename="jobpilot-jobs.csv"',
    },
  });

  const createObjectURL = vi.fn(() => "blob:export");
  const revokeObjectURL = vi.fn();
  (URL as unknown as { createObjectURL: unknown }).createObjectURL = createObjectURL;
  (URL as unknown as { revokeObjectURL: unknown }).revokeObjectURL = revokeObjectURL;
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});

  const name = await downloadExportData("jobs", "csv");

  expect(hoisted.get).toHaveBeenCalledWith("/export/jobs?format=csv", {
    responseType: "blob",
  });
  expect(name).toBe("jobpilot-jobs.csv");
  expect(createObjectURL).toHaveBeenCalledWith(blob);
  expect(click).toHaveBeenCalledTimes(1);
  expect(revokeObjectURL).toHaveBeenCalledWith("blob:export");

  click.mockRestore();
});

test("downloadMatchReport fetches the HTML report blob and downloads it", async () => {
  const blob = new Blob(["<!doctype html>"], { type: "text/html" });
  hoisted.get.mockResolvedValue({
    data: blob,
    headers: {
      "content-disposition":
        'attachment; filename="jobpilot-match-report.html"',
    },
  });

  const createObjectURL = vi.fn(() => "blob:report");
  const revokeObjectURL = vi.fn();
  (URL as unknown as { createObjectURL: unknown }).createObjectURL = createObjectURL;
  (URL as unknown as { revokeObjectURL: unknown }).revokeObjectURL = revokeObjectURL;
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});

  const name = await downloadMatchReport();

  expect(hoisted.get).toHaveBeenCalledWith("/export/matches/report", {
    responseType: "blob",
  });
  expect(name).toBe("jobpilot-match-report.html");
  expect(createObjectURL).toHaveBeenCalledWith(blob);
  expect(click).toHaveBeenCalledTimes(1);
  expect(revokeObjectURL).toHaveBeenCalledWith("blob:report");

  click.mockRestore();
});
