import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import Icon from "./Icon";

export const SHORTCUT_HELP_EVENT = "jobpilot:shortcut-help";

const GO_ROUTES: Record<string, string> = {
  h: "/",
  j: "/jobs",
  a: "/applications",
  s: "/settings",
};

const SHORTCUTS: { keys: string; label: string }[] = [
  { keys: "⌘K / Ctrl K", label: "打开命令面板" },
  { keys: "g h", label: "前往我的简历" },
  { keys: "g j", label: "前往岗位池" },
  { keys: "g a", label: "前往投递看板" },
  { keys: "g s", label: "前往 LLM 设置" },
  { keys: "?", label: "打开这个帮助面板" },
  { keys: "Esc", label: "关闭对话框" },
];

function isEditable(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null;
  if (!element || !element.tagName) return false;
  const tag = element.tagName.toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || element.isContentEditable;
}

/** Gmail-style `g`-prefixed navigation plus a `?` shortcut sheet. */
export default function KeyboardShortcuts() {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const pending = useRef("");
  const timer = useRef<number | undefined>(undefined);
  const closeRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "Escape" && open) {
        setOpen(false);
        return;
      }
      if (isEditable(event.target)) return;
      if (event.key === "?") {
        event.preventDefault();
        setOpen(true);
        return;
      }
      if (open) return;
      if (event.key === "g") {
        pending.current = "g";
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => {
          pending.current = "";
        }, 800);
        return;
      }
      if (pending.current === "g" && GO_ROUTES[event.key]) {
        event.preventDefault();
        pending.current = "";
        navigate(GO_ROUTES[event.key]);
      }
    };
    const onHelp = () => setOpen(true);

    window.addEventListener("keydown", onKey);
    window.addEventListener(SHORTCUT_HELP_EVENT, onHelp);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(SHORTCUT_HELP_EVENT, onHelp);
      window.clearTimeout(timer.current);
    };
  }, [navigate, open]);

  useEffect(() => {
    if (open) {
      window.setTimeout(() => closeRef.current?.focus(), 20);
    }
  }, [open]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[75] flex items-start justify-center px-4 pt-[14vh]"
      style={{ background: "rgba(3,6,12,.55)", backdropFilter: "blur(6px)" }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) setOpen(false);
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="键盘快捷键"
        className="jp-card w-full max-w-md p-5 shadow-lift animate-rise"
      >
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-display text-lg font-bold">键盘快捷键</h2>
          <button
            ref={closeRef}
            type="button"
            aria-label="关闭键盘快捷键"
            onClick={() => setOpen(false)}
            className="grid h-8 w-8 place-items-center rounded-lg transition hover:bg-fg/10"
          >
            <Icon name="close" size={16} />
          </button>
        </div>
        <ul className="mt-4 divide-y" style={{ borderColor: "var(--border)" }}>
          {SHORTCUTS.map((row) => (
            <li key={row.keys} className="flex items-center justify-between gap-4 py-2.5">
              <span className="text-sm" style={{ color: "rgb(var(--c-muted))" }}>
                {row.label}
              </span>
              <kbd className="jp-chip font-mono text-[11px]">{row.keys}</kbd>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}