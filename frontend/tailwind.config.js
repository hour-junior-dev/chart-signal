/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{vue,js,ts}"],
  darkMode: "class",
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Kantumruy Pro"', "Inter", "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', '"Kantumruy Pro"', "ui-monospace", "monospace"],
      },
      colors: {
        desk: {
          bg: "#0B0E11",
          rail: "#0E1217",
          surface: "#141920",
          elevated: "#1B222C",
          border: "#232B36",
          muted: "#848E9C",
        },
        brand: {
          lime: "#F0B90B",
          limeHover: "#F8D12F",
          emerald: "#10B981",
        },
      },
    },
  },
  plugins: [],
};
