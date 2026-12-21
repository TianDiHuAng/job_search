/** @type {import('tailwindcss').Config} */
const rgb = (name) => `rgb(var(${name}) / <alpha-value>)`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: rgb("--c-bg"),
        surface: rgb("--c-surface"),
        fg: rgb("--c-fg"),
        muted: rgb("--c-muted"),
        faint: rgb("--c-faint"),
        hairline: rgb("--c-hairline"),
        primary: rgb("--c-primary"),
        primary2: rgb("--c-primary2"),
        contrast: rgb("--c-contrast"),
        accent: rgb("--c-accent"),
        success: rgb("--c-success"),
        warning: rgb("--c-warning"),
        danger: rgb("--c-danger"),
        // Legacy tokens kept for any remaining references.
        ink: { DEFAULT: "#0B1220", 700: "#111A2E" },
        porcelain: "#F5F7FB",
        line: "#E6E9F2",
        brand: { DEFAULT: "#4F46E5", 50: "#EEF2FF", 500: "#6366F1", 600: "#4338CA" },
        mint: "#10B981",
      },
      fontFamily: {
        display: ["var(--font-display)"],
        sans: ["var(--font-body)"],
        mono: ["var(--font-mono)"],
      },
      borderRadius: {
        lg: "var(--r-md)",
        xl: "var(--r-md)",
        "2xl": "var(--r-lg)",
        xl2: "var(--r-lg)",
      },
      boxShadow: {
        card: "var(--shadow-card)",
        lift: "var(--shadow-lift)",
      },
      keyframes: {
        rise: { "0%": { opacity: "0", transform: "translateY(8px)" }, "100%": { opacity: "1", transform: "translateY(0)" } },
        fade: { "0%": { opacity: "0" }, "100%": { opacity: "1" } },
      },
      animation: {
        rise: "rise .5s cubic-bezier(.22,1,.36,1) both",
        fade: "fade .4s ease both",
      },
    },
  },
  plugins: [],
};