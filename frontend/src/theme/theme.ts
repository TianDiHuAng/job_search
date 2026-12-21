export type ThemeId = "aurora" | "editorial" | "brutal" | "neon" | "chrome" | "crt";

export const THEME_STORAGE_KEY = "jobpilot.theme";
export const DEFAULT_THEME: ThemeId = "aurora";

export interface ThemeOption {
  id: ThemeId;
  label: string;
  hint: string;
  swatch: [string, string];
}

export const THEMES: ThemeOption[] = [
  {
    id: "aurora",
    label: "极光玻璃",
    hint: "深空极光 · 玻璃拟态",
    swatch: ["#6366F1", "#22D3EE"],
  },
  {
    id: "editorial",
    label: "纸感编辑",
    hint: "暖纸 · 衬线 · 森绿",
    swatch: ["#164E3C", "#B4552D"],
  },
  {
    id: "brutal",
    label: "粗野排版",
    hint: "硬边框 · 酸性黄 · 大字",
    swatch: ["#0A0A0A", "#D7FF3F"],
  },
  {
    id: "neon",
    label: "霓虹终端",
    hint: "近黑 · 荧光青绿 · 网格",
    swatch: ["#00F5C3", "#7CFF3F"],
  },
  {
    id: "chrome",
    label: "液态铬",
    hint: "液态金属 · 扫描线 · 单色铬",
    swatch: ["#94A3B8", "#E2E8F0"],
  },
  {
    id: "crt",
    label: "CRT 终端",
    hint: "磷光绿 · 扫描线 · 等宽",
    swatch: ["#0A1F12", "#7CFF9A"],
  },
];

export const THEME_IDS = THEMES.map((theme) => theme.id);

export function isThemeId(value: unknown): value is ThemeId {
  return typeof value === "string" && (THEME_IDS as string[]).includes(value);
}

/** Read the persisted theme, tolerating non-browser/test environments. */
export function readStoredTheme(): ThemeId {
  if (typeof localStorage === "undefined") {
    return DEFAULT_THEME;
  }
  const stored = localStorage.getItem(THEME_STORAGE_KEY);
  return isThemeId(stored) ? stored : DEFAULT_THEME;
}

/** Apply a theme to the document root (no-op outside a browser). */
export function applyTheme(theme: ThemeId): void {
  if (typeof document === "undefined") {
    return;
  }
  document.documentElement.dataset.theme = theme;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) {
    const colors: Record<ThemeId, string> = {
      aurora: "#070B14",
      editorial: "#F7F4EE",
      brutal: "#F2EFE6",
      neon: "#05070A",
      chrome: "#05070B",
      crt: "#040806",
    };
    meta.setAttribute("content", colors[theme]);
  }
}
