import { ChevronRight } from "lucide-react";
import { Fragment } from "react";
import { Link, useLocation } from "react-router-dom";

import { SECTION_LABELS } from "./nav";

export function Breadcrumbs() {
  const { pathname } = useLocation();
  const parts = pathname.split("/").filter(Boolean);
  const crumbs: { label: string; to?: string }[] = [{ label: "Home", to: "/" }];
  if (!parts.length) crumbs.push({ label: "Leaderboard" });
  parts.forEach((p, i) => {
    const to = "/" + parts.slice(0, i + 1).join("/");
    const label =
      i === 0 ? (SECTION_LABELS[p] ?? p) : p === "new" ? "New" : p === "import" && parts[0] === "datasets" ? "Import" : /^[0-9a-f-]{36}$/.test(p) ? p.slice(0, 8) : p;
    const link = parts[0] === "collections" && i === 0 ? "/datasets" : to; // collections are listed with datasets
    crumbs.push({ label, to: i < parts.length - 1 && !(parts[0] === "runs" && i === 0) ? link : undefined });
  });
  return (
    <nav className="flex items-center gap-2 text-sm">
      {crumbs.map((c, i) => (
        <Fragment key={i}>
          {i > 0 && <ChevronRight className="h-3.5 w-3.5 text-stone-400" />}
          {c.to && i < crumbs.length - 1 ? (
            <Link to={c.to} className="text-stone-500 hover:text-stone-900">
              {c.label}
            </Link>
          ) : (
            <span className="font-medium text-stone-900">{c.label}</span>
          )}
        </Fragment>
      ))}
    </nav>
  );
}
