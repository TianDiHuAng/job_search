import { useTheme } from "./ThemeContext";
import { THEMES } from "./theme";

/** Inline theme chooser used inside Settings (and anywhere chrome is unavailable). */
export default function ThemePicker() {
  const { theme, setTheme } = useTheme();

  return (
    <section className="jp-card p-5 sm:p-6" aria-labelledby="theme-picker-title">
      <h2 id="theme-picker-title" className="jp-section-title">
        界面主题
      </h2>
      <p className="jp-muted mt-1.5">选择你偏好的视觉风格，切换会立即生效并记住。</p>
      <div role="group" aria-label="界面主题" className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {THEMES.map((option) => {
          const active = option.id === theme;
          return (
            <button
              key={option.id}
              type="button"
              aria-pressed={active}
              data-theme-option={option.id}
              onClick={() => setTheme(option.id)}
              className="jp-btn jp-btn-sm justify-start gap-2 px-2.5"
              style={{
                background: active ? "var(--seg-active)" : "var(--input-bg)",
                border: `1px solid ${active ? "var(--border-strong)" : "var(--border)"}`,
                color: "rgb(var(--c-fg))",
              }}
            >
              <span
                className="inline-block h-4 w-4 shrink-0 rounded-full ring-1 ring-black/10"
                style={{ background: `linear-gradient(135deg, ${option.swatch[0]}, ${option.swatch[1]})` }}
                aria-hidden
              />
              <span className="text-[12px] font-semibold">{option.label}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
