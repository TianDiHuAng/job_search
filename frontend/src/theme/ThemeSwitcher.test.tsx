import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ThemeProvider } from "./ThemeContext";
import ThemeSwitcher from "./ThemeSwitcher";
import { THEME_STORAGE_KEY } from "./theme";

afterEach(() => {
  cleanup();
  document.documentElement.removeAttribute("data-theme");
  localStorage.clear();
});

function renderSwitcher() {
  return render(
    <ThemeProvider>
      <ThemeSwitcher />
    </ThemeProvider>,
  );
}

function themeButton(id: string): HTMLButtonElement {
  const el = document.querySelector(`[data-theme-option="${id}"]`);
  if (!(el instanceof HTMLButtonElement)) {
    throw new Error(`missing theme option: ${id}`);
  }
  return el;
}

describe("ThemeSwitcher", () => {
  it("renders all five theme options", () => {
    renderSwitcher();

    expect(screen.getAllByRole("button")).toHaveLength(5);
    for (const id of ["aurora", "editorial", "brutal", "neon", "chrome"]) {
      expect(document.querySelector(`[data-theme-option="${id}"]`)).not.toBeNull();
    }
  });

  it("switches to editorial and back to aurora, persisting the choice", () => {
    renderSwitcher();

    fireEvent.click(themeButton("editorial"));
    expect(document.documentElement.dataset.theme).toBe("editorial");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("editorial");
    expect(themeButton("editorial").getAttribute("aria-pressed")).toBe("true");

    fireEvent.click(themeButton("aurora"));
    expect(document.documentElement.dataset.theme).toBe("aurora");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("aurora");
    expect(themeButton("aurora").getAttribute("aria-pressed")).toBe("true");
  });

  it("selects the editorial theme by its Chinese label", () => {
    renderSwitcher();

    fireEvent.click(screen.getByRole("button", { name: /纸感编辑/ }));
    expect(document.documentElement.dataset.theme).toBe("editorial");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("editorial");
  });
});
