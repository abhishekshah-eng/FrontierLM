import clsx from "clsx";
import { BookOpen, FlaskConical, Menu, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";

import { CompareTray } from "@/features/compare/CompareTray";

import { Breadcrumbs } from "./Breadcrumbs";
import { CommandPalette } from "./CommandPalette";
import { NAV } from "./nav";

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
            <Link
              to="/experiments/new"
              className="flex h-10 items-center gap-2 rounded-md bg-brand-700 px-4 text-sm font-medium text-white hover:bg-brand-800"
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
            {NAV.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={navClass}>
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
