import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useRef, useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { useFocusTrap } from "./useFocusTrap";

afterEach(cleanup);

function Harness() {
  const [open, setOpen] = useState(false);
  const panelRef = useRef<HTMLDivElement | null>(null);
  useFocusTrap(panelRef, open);

  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>
        打开
      </button>
      {open ? (
        <div ref={panelRef} data-testid="panel" tabIndex={-1}>
          <button type="button">第一项</button>
          <button type="button">中间项</button>
          <button type="button" onClick={() => setOpen(false)}>
            关闭
          </button>
        </div>
      ) : null}
    </div>
  );
}

describe("useFocusTrap", () => {
  it("focuses the first element on activation and traps Tab at the edges", () => {
    render(<Harness />);
    const trigger = screen.getByRole("button", { name: "打开" });
    trigger.focus();
    fireEvent.click(trigger);

    const panel = screen.getByTestId("panel");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "第一项" }));

    // Shift+Tab on the first element wraps to the last.
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "关闭" }));

    // Tab on the last element wraps back to the first.
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "第一项" }));

    expect(panel.contains(document.activeElement)).toBe(true);
  });

  it("restores focus to the previously focused element on deactivation", () => {
    render(<Harness />);
    const trigger = screen.getByRole("button", { name: "打开" });
    trigger.focus();
    fireEvent.click(trigger);

    fireEvent.click(screen.getByRole("button", { name: "关闭" }));

    expect(screen.queryByTestId("panel")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });
});
