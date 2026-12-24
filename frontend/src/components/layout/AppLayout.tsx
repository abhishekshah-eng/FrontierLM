import clsx from "clsx";
import { BookOpen, ChevronDown, FlaskConical, Menu, Moon, Search, Sun } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";

import { CompareTray } from "@/features/compare/CompareTray";
import { useTheme } from "@/hooks/useTheme";

import { Breadcrumbs } from "./Breadcrumbs";
import { CommandPalette } from "./CommandPalette";
import { MORE_NAV, NAV } from "./nav";

function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2.5">
      <span className="flex h-7 w-7 items-center justify-center rounded border border-stone-300 bg-white font-mono text-[11px] font-semibold text-brand-700">
        [f]
      </span>
      <span className="text-[15px] font-semibold tracking-tight text-stone-900">FrontierLM</span>
    </Link>
  );
}

const navClass = ({ isActive }: { isActive: boolean }) =>
  clsx(
    "whitespace-nowrap rounded-md px-2.5 py-1.5 text-sm transition-colors",
    isActive ? "bg-stone-900 font-medium text-white" : "text-stone-600 hover:bg-stone-200/60 hover:text-stone-900",
  );

function MoreMenu() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { pathname } = useLocation();
  const active = MORE_NAV.some((n) => pathname.startsWith(n.to));
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  return (
    <div className="relative" ref={ref}>
      <button onClick={() => setOpen((o) => !o)} className={clsx(navClass({ isActive: active }), "flex items-center gap-1")}>
        More <ChevronDown className="h-3.5 w-3.5" />
      </button>
      {open && (
        <div className="absolute left-0 top-full z-50 mt-1.5 w-64 rounded-lg border border-line bg-white p-1.5 shadow-lg">
          {MORE_NAV.map((n) => (
            <Link key={n.to} to={n.to} className="block rounded-md px-3 py-2 hover:bg-stone-100">
              <div className="text-sm font-medium text-stone-900">{n.label}</div>
              <div className="text-xs text-stone-500">{n.hint}</div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

export function AppLayout() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setMobileOpen(false), [pathname]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-40 border-t-[3px] border-brand-700 bg-canvas/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-[1240px] items-center gap-6 px-5">
          <Logo />
          <nav className="hidden flex-1 items-center gap-0.5 lg:flex">
            {NAV.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={navClass}>
                {item.label}
              </NavLink>
            ))}
            <MoreMenu />
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <button
              onClick={() => setPaletteOpen(true)}
              className="hidden h-10 w-44 items-center gap-2 rounded-md border border-stone-300 bg-white px-3 text-sm text-stone-600 hover:border-stone-400 sm:flex"
            >
              <Search className="h-4 w-4" />
              <span className="flex-1 text-left">Search</span>
              <span className="kbd">Ctrl K</span>
            </button>
            <ThemeToggle />
            <Link
              to="/experiments/new"
              className="flex h-10 items-center gap-2 whitespace-nowrap rounded-md bg-brand-700 px-4 text-sm font-medium text-white hover:bg-brand-800"
            >
              <FlaskConical className="h-4 w-4" /> Run benchmark
            </Link>
            <button className="rounded-md border border-stone-300 bg-white p-2.5 lg:hidden" onClick={() => setMobileOpen((o) => !o)} aria-label="Menu">
              <Menu className="h-4 w-4" />
            </button>
          </div>
        </div>
        {mobileOpen && (
          <nav className="flex flex-wrap gap-1 border-t border-line px-5 py-2 lg:hidden">
            {[...NAV, ...MORE_NAV].map((item) => (
              <NavLink key={item.to} to={item.to} end={"end" in item ? item.end : undefined} className={navClass}>
                {item.label}
              </NavLink>
            ))}
          </nav>
        )}
        <div className="border-y border-line bg-canvas">
          <div className="mx-auto flex h-11 max-w-[1240px] items-center justify-between px-5">
            <Breadcrumbs />
            <Link to="/methodology" className="hidden items-center gap-1.5 text-sm text-stone-600 hover:text-stone-900 sm:flex">
              <BookOpen className="h-3.5 w-3.5" /> How we score →
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1240px] flex-1 px-5 py-10">
        <Outlet />
      </main>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-[1240px] flex-wrap items-center justify-between gap-3 px-5 py-6 text-xs text-stone-500">
          <span>FrontierLM · reproducible benchmarks for API and GPU-hosted models</span>
          <span>Scores are never interpolated · every result links to its frozen manifest</span>
        </div>
      </footer>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
      <CompareTray />
    </div>
  );
}

function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const label = theme === "dark" ? "Switch to light mode" : "Switch to dark mode";
  return (
    <button
      type="button"
      onClick={toggle}
      title={label}
      aria-label={label}
      className="flex h-10 w-10 items-center justify-center rounded-md border border-stone-300 bg-white text-stone-700 hover:border-stone-400 hover:text-stone-900"
    >
      {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
    </button>
  );
}
