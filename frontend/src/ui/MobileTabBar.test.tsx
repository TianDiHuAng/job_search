import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import MobileTabBar from "./MobileTabBar";

afterEach(cleanup);

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <MobileTabBar />
    </MemoryRouter>,
  );
}

describe("MobileTabBar", () => {
  it("renders the four primary destinations", () => {
    renderAt("/");
    const nav = screen.getByRole("navigation", { name: "移动端主导航" });
    const links = nav.querySelectorAll("a");
    expect(links).toHaveLength(4);
    expect(Array.from(links).map((link) => link.textContent)).toEqual([
      "简历",
      "岗位",
      "看板",
      "设置",
    ]);
  });

  it("marks the current destination as active", () => {
    renderAt("/jobs");
    const nav = screen.getByRole("navigation", { name: "移动端主导航" });
    const active = nav.querySelector(".jp-mobile-tab.is-active");
    expect(active?.textContent).toBe("岗位");
    expect(active?.getAttribute("aria-current")).toBe("page");
  });
});