/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: "#0B1220", 700: "#111A2E" },
        porcelain: "#F5F7FB",
        line: "#E6E9F2",
        brand: {
          DEFAULT: "#4F46E5",
          50: "#EEF2FF",
          500: "#6366F1",
          600: "#4338CA",
        },
        accent: "#06B6D4",
        mint: "#10B981",
        amber: {
          DEFAULT: "#F59E0B",
          50: "#FFFBEB",
          700: "#B45309",
          800: "#92400E",
          900: "#78350F",
        },
        rose: "#F43F5E",
      },
      fontFamily: {
        display: ["Sora", "Segoe UI Variable Display", "system-ui", "sans-serif"],
        sans: ["Manrope", "Segoe UI", "system-ui", "sans-serif"],
      },
      borderRadius: {
        xl2: "1.15rem",
      },
      boxShadow: {
        card: "0 1px 2px rgba(11,18,32,.04), 0 8px 24px -12px rgba(11,18,32,.12)",
        lift: "0 12px 44px -14px rgba(11,18,32,.24)",
      },
      keyframes: {
        rise: {
          "0%": { opacity: "0", transform: "translateY(8px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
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
