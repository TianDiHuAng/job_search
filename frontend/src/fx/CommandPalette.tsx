import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import api from "../api/client";
import { useTheme } from "../theme/ThemeContext";
import { THEMES } from "../theme/theme";
import Icon, { type IconName } from "../ui/Icon";
import { SHORTCUT_HELP_EVENT } from "../ui/KeyboardShortcuts";
import { useToast } from "../ui/Toast";

interface Command {
  id: string;
  label: string;
  hint: string;
  keywords: string;
  icon: IconName;
  run: () => void | Promise<void>;
}

export default function CommandPalette() {
  const navigate = useNavigate();
  const { setTheme } = useTheme();
  const { push } = useToast();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);

  const commands = useMemo<Command[]>(() => {
    const go = (path: string) => () => {
      setOpen(false);
      navigate(path);
    };
    const routes: Command[] = [
      { id: "resumes", label: "我的简历", hint: "跳转", keywords: "resume 简历 首页", icon: "resume", run: go("/") },
      { id: "jobs", label: "岗位池", hint: "跳转", keywords: "jobs 岗位 爬取 匹配", icon: "jobs", run: go("/jobs") },
      { id: "crawl", label: "开始爬取", hint: "动作", keywords: "crawl 爬取 抓取 开始", icon: "play", run: go("/jobs?intent=crawl") },
      { id: "match", label: "批量匹配", hint: "动作", keywords: "match 匹配 批量", icon: "sparkles", run: go("/jobs?intent=match") },
      { id: "applications", label: "投递看板", hint: "跳转", keywords: "applications 看板 投递", icon: "board", run: go("/applications") },
      { id: "settings", label: "LLM 设置", hint: "跳转", keywords: "settings llm 设置 模型", icon: "settings", run: go("/settings") },
      {
        id: "new-resume",
        label: "新建简历",
        hint: "动作",
        keywords: "new resume create 新建 创建 简历",
        icon: "plus",
        run: async () => {
          setOpen(false);
          try {
            const { data } = await api.post<{ id: number }>("/resumes", {});
            push("简历已创建", "success");
            navigate(`/resumes/${data.id}`);
          } catch {
            push("创建简历失败，请稍后重试", "error");
            navigate("/");
          }
        },
      },
      {
        id: "shortcuts",
        label: "键盘快捷键",
        hint: "帮助",
        keywords: "help shortcut 快捷键 帮助 键盘",
        icon: "command",
        run: () => {
          setOpen(false);
          window.dispatchEvent(new Event(SHORTCUT_HELP_EVENT));
        },
      },
    ];
    const themes: Command[] = THEMES.map((theme) => ({
      id: `theme-${theme.id}`,
      label: `主题：${theme.label}`,
      hint: theme.hint,
      keywords: `theme 主题 ${theme.id} ${theme.label}`,
      icon: "sparkles",
      run: () => {
        setTheme(theme.id);
        setOpen(false);
      },
    }));
    return [...routes, ...themes];
  }, [navigate, setTheme, push]);

  const filtered = useMemo(() => {
    const term = query.trim().toLowerCase();
    if (!term) return commands;
    return commands.filter((command) =>
      `${command.label} ${command.keywords}`.toLowerCase().includes(term),
    );
  }, [commands, query]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((value) => !value);
        return;
      }
      if (!open) return;
      if (event.key === "Escape") {
        setOpen(false);
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        setActive((index) => Math.min(index + 1, Math.max(filtered.length - 1, 0)));
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        setActive((index) => Math.max(index - 1, 0));
      } else if (event.key === "Enter") {
        event.preventDefault();
        filtered[active]?.run();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, filtered, active]);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActive(0);
      window.setTimeout(() => inputRef.current?.focus(), 20);
    } else {
      triggerRef.current?.focus();
    }
  }, [open]);

  useEffect(() => {
    setActive(0);
  }, [query]);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen(true)}
        className="jp-btn jp-btn-ghost jp-utility fixed bottom-4 left-4 z-50 gap-2 px-3 py-2 text-xs shadow-lift"
        aria-label="打开命令面板"
      >
        <span className="font-mono">⌘K</span>
        <span className="hidden sm:inline">命令</span>
      </button>

      {open ? (
        <div
          className="fixed inset-0 z-[70] flex items-start justify-center px-4 pt-[12vh]"
          style={{ background: "rgba(3,6,12,.55)", backdropFilter: "blur(6px)" }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setOpen(false);
          }}
        >
          <div
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-label="命令面板"
            className="jp-card w-full max-w-lg overflow-hidden p-0 shadow-lift animate-rise"
            onKeyDown={(event) => {
              if (event.key !== "Tab") return;
              const node = dialogRef.current;
              if (!node) return;
              const focusable = Array.from(
                node.querySelectorAll<HTMLElement>('input, button, [tabindex]:not([tabindex="-1"])'),
              ).filter((element) => !element.hasAttribute("disabled"));
              if (focusable.length === 0) return;
              const first = focusable[0];
              const last = focusable[focusable.length - 1];
              if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
              } else if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
              }
            }}
          >
            <div className="flex items-center gap-2 border-b px-4 py-3" style={{ borderColor: "var(--border)" }}>
              <span className="font-mono text-xs" style={{ color: "rgb(var(--c-primary))" }}>
                ⌘K
              </span>
              <input
                ref={inputRef}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="跳转页面或切换主题…"
                aria-label="搜索命令"
                className="w-full bg-transparent text-sm outline-none placeholder:text-faint"
                style={{ color: "rgb(var(--c-fg))" }}
              />
              <button type="button" onClick={() => setOpen(false)} className="text-xs" style={{ color: "rgb(var(--c-muted))" }}>
                Esc
              </button>
            </div>
            <ul className="max-h-[42vh] overflow-y-auto p-1.5">
              {filtered.length === 0 ? (
                <li className="px-3 py-6 text-center text-sm" style={{ color: "rgb(var(--c-muted))" }}>
                  没有匹配的命令
                </li>
              ) : (
                filtered.map((command, index) => (
                  <li key={command.id}>
                    <button
                      type="button"
                      onMouseEnter={() => setActive(index)}
                      onClick={() => command.run()}
                      className="flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2.5 text-left text-sm transition"
                      style={{
                        background: index === active ? "var(--seg-active)" : "transparent",
                        color: "rgb(var(--c-fg))",
                      }}
                    >
                      <span className="flex items-center gap-2.5">
                        <Icon name={command.icon} size={15} />
                        <span>{command.label}</span>
                      </span>
                      <span className="text-[11px]" style={{ color: "rgb(var(--c-muted))" }}>
                        {command.hint}
                      </span>
                    </button>
                  </li>
                ))
              )}
            </ul>
            <div className="flex items-center gap-3 border-t px-4 py-2 text-[11px]" style={{ borderColor: "var(--border)", color: "rgb(var(--c-muted))" }}>
              <span>↑↓ 选择</span>
              <span>↵ 执行</span>
              <span>Esc 关闭</span>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
