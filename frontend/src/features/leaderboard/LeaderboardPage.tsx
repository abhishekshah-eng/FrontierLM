import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { Card, CardHeader } from "@/components/ui/Card";
import { inputClass } from "@/components/ui/Field";
import { StatTile } from "@/components/ui/StatTile";
import { ErrorState, Spinner } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useBenchmarks, useLeaderboard, useOverview } from "@/hooks/queries";
import type { LeaderboardRow } from "@/lib/api/types";
import { fmtCompact, fmtDate, fmtScore, fmtUsd } from "@/lib/format";

import { conditionsSummary } from "./ConditionsBadge";
import { LeaderboardTable } from "./LeaderboardTable";

type TypeFilter = "all" | "proprietary" | "open_weight";

function Picks({ rows }: { rows: LeaderboardRow[] }) {
  const scored = rows.filter((r) => r.score !== null);
  if (!scored.length) return null;
  const best = scored[0];
  const priced = scored.filter((r) => r.model.output_price_per_mtok);
  const value = priced.length
    ? priced.reduce((a, b) => (b.score! / b.model.output_price_per_mtok! > a.score! / a.model.output_price_per_mtok! ? b : a))
    : null;
  const timed = scored.filter((r) => r.avg_latency_ms);
  const fastest = timed.length ? timed.reduce((a, b) => (b.avg_latency_ms! < a.avg_latency_ms! ? b : a)) : null;
  const picks = [
    { label: "Highest score", row: best, metric: `${fmtScore(best.score)} pts` },
    value && { label: "Best value", row: value, metric: `${fmtUsd(value.model.output_price_per_mtok)} / 1M out` },
    fastest && { label: "Fastest", row: fastest, metric: `${Math.round(fastest.avg_latency_ms!)} ms avg` },
  ].filter(Boolean) as { label: string; row: LeaderboardRow; metric: string }[];

  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {picks.map((p) => (
        <Link
          key={p.label}
          to={`/models/${p.row.model.slug}`}
          className="group rounded-xl border border-stone-200 bg-white px-4 py-3 shadow-sm transition hover:border-brand-300"
        >
          <div className="text-xs font-semibold uppercase tracking-wide text-stone-500">{p.label}</div>
          <div className="mt-1 font-semibold text-stone-900 group-hover:text-brand-700">{p.row.model.display_name}</div>
          <div className="text-sm text-stone-500">{p.metric}</div>
        </Link>
      ))}
    </div>
  );
}

export function LeaderboardPage() {
  const overview = useOverview();
  const benchmarks = useBenchmarks();
  const [benchmark, setBenchmark] = useState<string>("");
  const [typeFilter, setTypeFilter] = useState<TypeFilter>("all");
  const [search, setSearch] = useState("");

  useEffect(() => {
    if (!benchmark && benchmarks.data?.length) setBenchmark(benchmarks.data[0].slug);
  }, [benchmark, benchmarks.data]);

  const board = useLeaderboard(benchmark || undefined);

  const rows = useMemo(() => {
    const all = board.data?.rows ?? [];
    return all.filter(
      (r) =>
        (typeFilter === "all" || r.model.model_type === typeFilter) &&
        (!search || `${r.model.display_name} ${r.model.provider}`.toLowerCase().includes(search.toLowerCase())),
    );
  }, [board.data, typeFilter, search]);

  const lastUpdated = board.data?.rows.reduce<string | null>((m, r) => (!m || r.evaluated_at > m ? r.evaluated_at : m), null);
  const reference = board.data?.rows.find((r) => r.comparable)?.conditions;

  return (
    <div className="space-y-8">
      <section>
        <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-brand-600">AI model leaderboard</div>
        <h1 className="text-3xl font-bold tracking-tight text-stone-900 sm:text-4xl">Frontier model rankings</h1>
        <p className="mt-3 max-w-3xl text-stone-600">
          Reproducible scores for API and GPU-hosted models. Every number comes from our own runs with a frozen manifest —
          dataset checksum, prompt version, generation parameters and evaluator — and missing scores are never interpolated.
        </p>
        <p className="mt-2 text-xs text-stone-500">Last updated {fmtDate(lastUpdated)}</p>
      </section>

      <section className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <StatTile label="Models" value={overview.data?.models ?? "—"} />
        <StatTile label="Benchmarks" value={overview.data?.benchmarks ?? "—"} />
        <StatTile label="Experiments" value={overview.data?.experiments ?? "—"} />
        <StatTile label="Evaluated runs" value={overview.data?.evaluated_runs ?? "—"} />
        <StatTile label="Answers scored" value={fmtCompact(overview.data?.samples_scored)} />
      </section>

      {board.data && <Picks rows={board.data.rows} />}

      <Card>
        <CardHeader
          title="Overall rankings"
          subtitle={board.data?.benchmark.description}
          actions={
            benchmarks.data && benchmarks.data.length > 1 ? (
              <Tabs tabs={benchmarks.data.map((b) => ({ value: b.slug, label: b.name }))} value={benchmark} onChange={setBenchmark} />
            ) : (
              board.data && <span className="rounded-md bg-stone-100 px-2.5 py-1 text-sm font-medium">{board.data.benchmark.name}</span>
            )
          }
        />
        <div className="flex flex-wrap items-center gap-3 border-b border-stone-100 px-5 py-3">
          <Tabs<TypeFilter>
            tabs={[
              { value: "all", label: "All" },
              { value: "proprietary", label: "Proprietary" },
              { value: "open_weight", label: "Open weight" },
            ]}
            value={typeFilter}
            onChange={setTypeFilter}
          />
          <input
            className={`${inputClass} w-full max-w-xs`}
            placeholder="Search models or providers…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        {benchmarks.isLoading || board.isLoading ? (
          <Spinner />
        ) : board.error ? (
          <ErrorState error={board.error} />
        ) : !benchmarks.data?.length ? (
          <div className="p-8 text-center text-sm text-stone-500">
            No benchmarks yet. <Link className="link" to="/datasets">Import MMLU</Link> to get started.
          </div>
        ) : (
          <LeaderboardTable rows={rows} />
        )}
        {reference && (
          <div className="border-t border-stone-100 bg-stone-50/60 px-5 py-3 text-xs text-stone-500">
            <span className="font-semibold text-stone-600">Reference conditions: </span>
            <span className="whitespace-pre-line">{conditionsSummary(reference).replace(/\n/g, " · ")}</span>
          </div>
        )}
      </Card>
    </div>
  );
}
