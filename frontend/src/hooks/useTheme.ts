import { useCallback, useEffect, useState } from "react";

export type Theme = "light" | "dark";
const KEY = "frontierlm.theme";

/** The theme set on <html> by the inline script in index.html (saved choice, else the system's). */
const current = (): Theme => (document.documentElement.classList.contains("dark") ? "dark" : "light");

export function applyTheme(theme: Theme) {
  document.documentElement.classList.toggle("dark", theme === "dark");
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(current);

  // Follow the system setting until the user picks a theme.
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = (e: MediaQueryListEvent) => {
      if (localStorage.getItem(KEY)) return;
      const next = e.matches ? "dark" : "light";
      applyTheme(next);
      setTheme(next);
    };
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);

  const toggle = useCallback(() => {
    const next: Theme = current() === "dark" ? "light" : "dark";
    applyTheme(next);
    localStorage.setItem(KEY, next);
    setTheme(next);
  }, []);

  return { theme, toggle };
}
