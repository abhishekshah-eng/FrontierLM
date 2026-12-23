import clsx from "clsx";
import { Link, NavLink, Outlet } from "react-router-dom";

const NAV = [
  { to: "/", label: "Leaderboard", end: true },
  { to: "/benchmarks", label: "Benchmarks" },
  { to: "/models", label: "Models" },
  { to: "/compare", label: "Compare" },
  { to: "/configs", label: "Configs" },
  { to: "/experiments", label: "Experiments" },
  { to: "/datasets", label: "Datasets" },
  { to: "/methodology", label: "Methodology" },
];

function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-sm font-black text-white">F</span>
      <span className="text-base font-bold tracking-tight text-slate-900">
        Frontier<span className="text-brand-600">LM</span>
      </span>
    </Link>
  );
}

export function AppLayout() {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-40 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-6 px-4 sm:px-6">
          <Logo />
          <nav className="hidden flex-1 items-center gap-1 overflow-x-auto md:flex">
            {NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  clsx(
                    "whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                    isActive ? "bg-slate-100 text-slate-900" : "text-slate-600 hover:text-slate-900",
                  )
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
          <Link
            to="/experiments/new"
            className="ml-auto rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white shadow-sm hover:bg-brand-700"
          >
            Run benchmark
          </Link>
        </div>
        <nav className="flex gap-1 overflow-x-auto border-t border-slate-100 px-3 py-1.5 md:hidden">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                clsx("whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium", isActive ? "bg-slate-100" : "text-slate-600")
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6">
        <Outlet />
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-6 text-xs text-slate-500 sm:px-6">
          <span>FrontierLM · reproducible benchmarks for API and GPU-hosted models</span>
          <span>Scores are never interpolated · every result links to its frozen manifest</span>
        </div>
      </footer>
    </div>
  );
}
