const v = (name) => `rgb(var(--c-${name}) / <alpha-value>)`;
const SHADES = ["50", "100", "200", "300", "400", "500", "600", "700", "800", "900", "950"];
const scale = (name) => Object.fromEntries(SHADES.map((s) => [s, v(`${name}-${s}`)]));

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        // BenchLM type: Geist for UI/data/display, Geist Mono for code. Self-hosted (fontsource).
        sans: ["Geist Variable", "Geist", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        mono: ["Geist Mono Variable", "Geist Mono", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      // BenchLM radii: chips 3px, controls 4px, cards/panels 6px.
      borderRadius: { sm: "2px", DEFAULT: "3px", md: "4px", lg: "6px", xl: "8px" },
      // Every colour reads a CSS variable (src/styles/theme.css), so one class on <html> switches
      // the whole site between the warm-paper light theme and the BenchLM-style dark theme.
      colors: {
        white: v("white"),
        canvas: v("canvas"),
        line: v("line"),
        subtle: v("subtle"), // row hover, footers of cards
        head: v("head"), // table header tint
        tile: v("tile"), // logo tiles stay white in both themes
        stone: scale("stone"),
        brand: scale("brand"),
        emerald: scale("emerald"),
        rose: scale("rose"),
        amber: scale("amber"),
        sky: scale("sky"),
        violet: scale("violet"),
        red: scale("red"),
        green: scale("green"),
        blue: scale("blue"),
        slate: scale("slate"),
      },
      fontSize: { "2xs": ["0.6875rem", "1rem"] },
    },
  },
  plugins: [],
};
