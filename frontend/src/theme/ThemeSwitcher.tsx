import { useTheme } from "./ThemeContext";
import { THEMES } from "./theme";

export default function ThemeSwitcher() {
  const { theme, setTheme } = useTheme();

  return (
    <div className="fixed bottom-4 right-4 z-50" data-testid="theme-switcher">
      <div className="jp-card p-2.5 shadow-lift">
        <div className="mb-2 flex items-center gap-2 px-1">
          <span className="jp-eyebrow text-[10px]">主题</span>
          <span className="h-px flex-1" style={{ background: "var(--border)" }} />
        </div>
        <div role="group" aria-label="切换主题" className="grid grid-cols-2 gap-1.5">
          {THEMES.map((option) => {
            const active = option.id === theme;
            return (
              <button
                key={option.id}
                type="button"
                aria-pressed={active}
                data-theme-option={option.id}
                onClick={() => setTheme(option.id)}
                className="jp-btn jp-btn-sm justify-start gap-2 px-2"
                style={{
                  background: active ? "var(--seg-active)" : "transparent",
                  border: `1px solid ${active ? "var(--border-strong)" : "transparent"}`,
                  color: "rgb(var(--c-fg))",
                }}
                title={option.hint}
              >
                <span
                  className="inline-block h-3.5 w-3.5 shrink-0 rounded-full ring-1 ring-black/10"
                  style={{
                    background: `linear-gradient(135deg, ${option.swatch[0]}, ${option.swatch[1]})`,
                  }}
                  aria-hidden
                />
                <span className="whitespace-nowrap text-[11px] font-semibold">
                  {option.label}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}