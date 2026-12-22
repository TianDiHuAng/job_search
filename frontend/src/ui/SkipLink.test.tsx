import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import SkipLink from "./SkipLink";

afterEach(cleanup);

describe("SkipLink", () => {
  it("renders a link to the main content with accessible text", () => {
    render(<SkipLink />);

    const link = screen.getByRole("link", { name: "跳到主要内容" });
    expect(link.getAttribute("href")).toBe("#main-content");
    expect(link.className).toContain("jp-skip-link");
  });
});
