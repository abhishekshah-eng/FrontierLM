import clsx from "clsx";
import { ArrowUpRight, BadgeCheck, Database, Quote } from "lucide-react";
import { useState } from "react";

import type { LedgerRow, Provenance } from "@/lib/api/types";

/** An official logo from /public/logos, or the name's initial when there is none. */
export function OrgLogo({
  src,
  name,
  size = 16,
  className,
}: {
  src: string | null | undefined;
  name: string;
  size?: number;
  className?: string;
}) {
  const [failed, setFailed] = useState(false);
  const box = { width: size, height: size };
  if (!src || failed) {
    return (
      <span
        style={box}
        className={clsx(
          "inline-flex shrink-0 items-center justify-center rounded-sm bg-stone-200 text-[9px] font-semibold text-stone-600",
          className,
        )}
        aria-hidden
      >
        {name.slice(0, 1).toUpperCase()}
      </span>
    );
  }
  return (
    <img
      src={src}
      alt=""
      style={box}
      onError={() => setFailed(true)}
      className={clsx("shrink-0 rounded-sm object-contain", className)}
    />
  );
}

const isPct = (unit: string) => unit === "%";

/** "62.4%", "1,417", "60.4 fixes", "0.21 Brier". */
export function fmtValue(value: number, unit: string): string {
  if (isPct(unit)) return `${value.toFixed(1)}%`;
  const digits = Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2;
  const n = value.toLocaleString(undefined, {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits === 0 ? 0 : 1,
  });
  return unit && !["score", "elo"].includes(unit.toLowerCase())
    ? `${n} ${unit}`
    : n;
}

/** How far a row sits from the best verified result, in the benchmark's unit. */
export function fmtGap(row: LedgerRow): string {
  if (row.gap === null) return "—";
  const g = Math.abs(row.gap);
  if (g < 1e-9) return "Leads";
  const n = g.toLocaleString(undefined, {
    maximumFractionDigits: g >= 100 ? 0 : 1,
  });
  return row.gap > 0 ? `${n} behind` : `${n} ahead`;
}

/** Bar position 0..1 for a value, on 0–100 for percentages and relative to the best row otherwise. */
export function barFraction(value: number, row: LedgerRow): number {
  const best = row.best?.value ?? value;
  if (isPct(row.benchmark.unit)) return Math.max(0, Math.min(1, value / 100));
  if (row.benchmark.lower_is_better) {
    const low = Math.min(value, best);
    return value > 0 ? Math.max(0, Math.min(1, low / value)) : 0;
  }
  const top = Math.max(value, best);
  return top > 0 ? Math.max(0, Math.min(1, value / top)) : 0;
}

export function VersusBar({ row }: { row: LedgerRow }) {
  const self = barFraction(row.value, row);
  const best = row.best ? barFraction(row.best.value, row) : null;
  return (
    <div className="w-56">
      <div className="relative h-2 rounded-full bg-stone-200">
        <div
          className="absolute inset-y-0 left-0 rounded-full bg-brand-500/80"
          style={{ width: `${self * 100}%` }}
        />
        {best !== null && (
          <div
            className="absolute -top-1 h-4 w-0.5 rounded bg-stone-900"
            style={{ left: `calc(${best * 100}% - 1px)` }}
            title="Best verified"
          />
        )}
      </div>
      <div
        className="mt-1.5 truncate text-xs text-stone-500"
        title={
          row.best ? `${row.best.model_name} · ${row.best.source}` : undefined
        }
      >
        {row.best ? (
          <>
            Best verified: {row.best.model_name} ·{" "}
            {fmtValue(row.best.value, row.benchmark.unit)}
          </>
        ) : (
          "No verified rows yet"
        )}
      </div>
    </div>
  );
}

/** A plain 0–100 bar for lab-reported percentages. */
export function ScaleBar({ value, unit }: { value: number; unit: string }) {
  if (!isPct(unit))
    return <span className="text-xs text-stone-400">not on a 0–100 scale</span>;
  return (
    <div className="h-2 w-56 rounded-full bg-stone-200">
      <div
        className="h-2 rounded-full bg-brand-500/80"
        style={{ width: `${Math.max(0, Math.min(100, value))}%` }}
      />
    </div>
  );
}

const VERB: Record<Provenance, string> = {
  lab: "Reported by",
  benchmark: "Run by",
  independent: "Run by",
  third_party: "Reported by",
  upstream: "Collected by",
};

export const PROVENANCE_HELP: Record<Provenance, string> = {
  lab: "Published by the model's developer (system card, launch post). Shown, never ranked.",
  benchmark: "Run by the benchmark's own maintainers on their leaderboard.",
  independent: "Run by an independent evaluator with its own harness.",
  third_party:
    "Another lab's number for this model, from that lab's own results table. Shown, never ranked.",
  upstream: "Collected by the source from elsewhere; who ran it is not stated.",
};

function runnerName(row: LedgerRow): string {
  if (row.runner) return row.runner;
  if (row.provenance === "benchmark") return row.benchmark.name;
  return row.source.name;
}

export function WhoRanIt({ row }: { row: LedgerRow }) {
  const verified =
    row.provenance === "benchmark" || row.provenance === "independent";
  const Icon =
    row.provenance === "lab" ? Quote : verified ? BadgeCheck : Database;
  const host = row.source_url ? hostOf(row.source_url) : null;
  return (
    <div className="min-w-0 max-w-xs" title={PROVENANCE_HELP[row.provenance]}>
      <div className="flex items-center gap-1.5 text-sm font-medium text-stone-900">
        {row.runner_lab ? (
          <OrgLogo
            src={row.runner_lab.logo}
            name={row.runner_lab.name}
            size={14}
          />
        ) : (
          <Icon
            className={clsx(
              "h-3.5 w-3.5 shrink-0",
              verified ? "text-emerald-600" : "text-stone-400",
            )}
          />
        )}
        <span className="truncate">
          {VERB[row.provenance]} {runnerName(row)}
        </span>
      </div>
      {row.source_url && (
        <a
          href={row.source_url}
          target="_blank"
          rel="noreferrer noopener"
          className="mt-0.5 inline-flex max-w-full items-center gap-1 text-xs text-brand-700 hover:underline"
        >
          <span className="truncate">{row.source_label || host}</span>
          <ArrowUpRight className="h-3 w-3 shrink-0" />
        </a>
      )}
      <div className="mt-0.5 flex items-center gap-1 text-[11px] text-stone-400">
        via <OrgLogo src={row.source.logo} name={row.source.name} size={11} />{" "}
        {row.source.name}
        {row.as_of && <> · {row.as_of}</>}
      </div>
    </div>
  );
}

export function UseInRanking({ row }: { row: LedgerRow }) {
  if (!row.counts)
    return <span className="text-sm text-stone-500">Shown only</span>;
  return (
    <div>
      <div className="text-sm font-medium text-stone-900">Counts</div>
      <div className="text-xs text-stone-500">
        {Math.round((row.weight ?? 0) * 100)}% ref. weight
      </div>
    </div>
  );
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}
