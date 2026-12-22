import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import KeyboardShortcuts, { SHORTCUT_HELP_EVENT } from "./KeyboardShortcuts";

afterEach(cleanup);

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname}</div>;
}

function renderShortcuts(initial = "/") {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <KeyboardShortcuts />
      <Routes>
        <Route path="*" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("KeyboardShortcuts", () => {
  it("navigates with g-prefixed shortcuts", () => {
    renderShortcuts("/");
    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "j" });
    expect(screen.getByTestId("location").textContent).toBe("/jobs");

    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "a" });
    expect(screen.getByTestId("location").textContent).toBe("/applications");
  });

  it("opens the help sheet with ? and closes on Escape", () => {
    renderShortcuts();
    fireEvent.keyDown(window, { key: "?" });
    expect(screen.getByRole("dialog", { name: "键盘快捷键" })).toBeTruthy();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens from the command palette event", () => {
    renderShortcuts();
    act(() => {
      window.dispatchEvent(new Event(SHORTCUT_HELP_EVENT));
    });
    expect(screen.getByRole("dialog", { name: "键盘快捷键" })).toBeTruthy();
  });

  it("ignores shortcuts while typing in a field", () => {
    renderShortcuts();
    const input = document.createElement("input");
    input.setAttribute("aria-label", "测试输入");
    document.body.appendChild(input);
    input.focus();

    fireEvent.keyDown(input, { key: "g" });
    fireEvent.keyDown(input, { key: "j" });
    expect(screen.getByTestId("location").textContent).toBe("/");

    fireEvent.keyDown(input, { key: "?" });
    expect(screen.queryByRole("dialog")).toBeNull();
    input.remove();
  });

  it("traps focus in the sheet and restores focus when closed", () => {
    renderShortcuts();
    const trigger = document.createElement("button");
    trigger.textContent = "previous";
    document.body.appendChild(trigger);
    trigger.focus();

    fireEvent.keyDown(window, { key: "?" });
    const dialog = screen.getByRole("dialog", { name: "键盘快捷键" });
    expect(dialog.contains(document.activeElement)).toBe(true);

    fireEvent.keyDown(document, { key: "Tab" });
    expect(dialog.contains(document.activeElement)).toBe(true);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
    trigger.remove();
  });
});
