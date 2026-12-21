import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import { ThemeProvider } from "../theme/ThemeContext";
import CommandPalette from "./CommandPalette";

afterEach(() => {
  cleanup();
  document.documentElement.removeAttribute("data-theme");
  localStorage.clear();
});

function renderPalette() {
  return render(
    <MemoryRouter>
      <ThemeProvider>
        <CommandPalette />
      </ThemeProvider>
    </MemoryRouter>,
  );
}

function openWithKeyboard() {
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
}

describe("CommandPalette", () => {
  it("opens with Ctrl+K and lists navigation commands", () => {
    renderPalette();
    expect(screen.queryByRole("dialog")).toBeNull();

    openWithKeyboard();

    expect(screen.getByRole("dialog", { name: "命令面板" })).toBeTruthy();
    expect(screen.getByText("岗位池")).toBeTruthy();
    expect(screen.getByText("投递看板")).toBeTruthy();
  });

  it("filters commands by the query", () => {
    renderPalette();
    openWithKeyboard();

    fireEvent.change(screen.getByLabelText("搜索命令"), { target: { value: "招聘" } });
    expect(screen.queryByText("岗位池")).toBeNull();

    fireEvent.change(screen.getByLabelText("搜索命令"), { target: { value: "岗位" } });
    expect(screen.getByText("岗位池")).toBeTruthy();
  });

  it("switches theme from a command and closes", () => {
    renderPalette();
    openWithKeyboard();

    fireEvent.click(screen.getByText("主题：纸感编辑"));
    expect(document.documentElement.dataset.theme).toBe("editorial");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("closes on Escape", () => {
    renderPalette();
    openWithKeyboard();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("traps Tab focus inside the dialog", () => {
    renderPalette();
    openWithKeyboard();

    const dialog = screen.getByRole("dialog");
    const buttons = within(dialog).getAllByRole("button");
    buttons[buttons.length - 1].focus();

    fireEvent.keyDown(dialog, { key: "Tab" });

    expect(document.activeElement).toBe(screen.getByLabelText("搜索命令"));
  });
});
