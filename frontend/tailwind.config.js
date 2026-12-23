/** @type {import('tailwindcss').Config} */
export default {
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
      colors: {
        // Warm paper canvas + deep indigo accent. Neutrals use Tailwind's warm `stone` scale.
        canvas: "#f7f6f2",
        line: "#e7e4dc",
        brand: {
          50: "#f1f1fb",
          100: "#e3e3f6",
          200: "#c9c8ee",
          300: "#a5a3e1",
          400: "#7c78cf",
          500: "#5b55bd",
          600: "#4842a5",
          700: "#3b3689",
          800: "#312d6f",
          900: "#29265b",
        },
      },
      fontSize: { "2xs": ["0.6875rem", "1rem"] },
    },
  },
  plugins: [],
};
