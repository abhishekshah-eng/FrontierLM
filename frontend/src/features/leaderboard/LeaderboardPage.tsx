import { BookOpen, FlaskConical, Gauge, Info, Medal, Zap } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { buttonClass } from "@/components/ui/Button";
import { CheckRow, FilterPanel, FilterSection } from "@/components/ui/Filters";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { Notice } from "@/components/ui/Notice";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { ScoreValue } from "@/components/ui/ScoreValue";
import { SearchInput } from "@/components/ui/SearchInput";
import { SortSelect } from "@/components/ui/SortSelect";
import { ErrorState, Spinner } from "@/components/ui/States";
import { Toggle } from "@/components/ui/Toggle";
import { useBenchmarks, useLeaderboards, useOverview } from "@/hooks/queries";
import type { BoardRow, LeaderboardRow } from "@/lib/api/types";
import { fmtCompact, fmtDate, fmtUsd } from "@/lib/format";
import { blendedPrice } from "@/lib/models";

import { conditionsSummary } from "./ConditionsBadge";
import { LeaderboardTable } from "./LeaderboardTable";

type License = "proprietary" | "open_weight";
type Sort = "rank" | "price" | "latency" | "name";

function Highlights({ rows }: { rows: LeaderboardRow[] }) {
  const scored = rows.filter((r) => r.score !== null);
  if (!scored.length) return null;
  const best = scored[0];
  const priced = scored.filter((r) => blendedPrice(r.model));
  const value = priced.length ? priced.reduce((a, b) => (b.score! / blendedPrice(b.model)! > a.score! / blendedPrice(a.model)! ? b : a)) : null;
  const timed = scored.filter((r) => r.avg_latency_ms);
  const fastest = timed.length ? timed.reduce((a, b) => (b.avg_latency_ms! < a.avg_latency_ms! ? b : a)) : null;
  const cards = [
    { label: "Top score", icon: Medal, row: best, metric: <ScoreValue score={best.score} size="md" /> },
    value && { label: "Best value", icon: Gauge, row: value, metric: <span className="text-base font-medium">{fmtUsd(blendedPrice(value.model))} / 1M</span> },
    fastest && { label: "Fastest", icon: Zap, row: fastest, metric: <span className="text-base font-medium">{Math.round(fastest.avg_latency_ms!)} ms</span> },
  ].filter(Boolean) as { label: string; icon: typeof Medal; row: LeaderboardRow; metric: JSX.Element }[];
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {cards.map((c) => (
        <Link key={c.label} to={`/models/${c.row.model.slug}`} className="group flex items-center gap-3 rounded-lg border border-line bg-white px-4 py-3.5 hover:border-stone-400">
          <ModelLogo provider={c.row.model.provider} model={`${c.row.model.slug} ${c.row.model.display_name}`} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5 text-xs text-stone-500">
              <c.icon className="h-3.5 w-3.5" /> {c.label}
            </div>
            <div className="truncate font-medium text-stone-900 group-hover:text-brand-700">{c.row.model.display_name}</div>
          </div>
          {c.metric}
        </Link>
      ))}
    </div>
  );
}

export function LeaderboardPage() {
  const [params, setParams] = useSearchParams();
  const overview = useOverview();
  const benchmarks = useBenchmarks();
  const param = params.get("benchmark");
  const selected = useMemo(() => (param ? param.split(",").filter(Boolean) : []), [param]);
  const [allRuns, setAllRuns] = useState(false);
  const [providers, setProviders] = useState<string[]>([]);
  const [license, setLicense] = useState<License[]>([]);
  const [comparableOnly, setComparableOnly] = useState(false);
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<Sort>("rank");

  const setSelected = (slugs: string[]) => setParams((p) => (p.set("benchmark", slugs.join(",")), p), { replace: true });
  // benchmarks with results first, then by name; a repeated name gets its slug as a hint
  const options = useMemo(() => {
    const list = [...(benchmarks.data ?? [])].sort((a, b) => Number(b.num_models > 0) - Number(a.num_models > 0) || a.name.localeCompare(b.name));
    const seen = new Map<string, number>();
    list.forEach((b) => seen.set(b.name, (seen.get(b.name) ?? 0) + 1));
    return list.map((b) => ({ ...b, duplicate: (seen.get(b.name) ?? 0) > 1 }));
  }, [benchmarks.data]);
  useEffect(() => {
    if (param === null && options.length) setSelected([options[0].slug]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [param, options]);

  const board = useLeaderboards(selected, allRuns);
  const allRows: BoardRow[] = board.rows;
  const providerCounts = useMemo(() => {
    const m = new Map<string, number>();
    allRows.forEach((r) => m.set(r.model.provider, (m.get(r.model.provider) ?? 0) + 1));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [allRows]);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const list = allRows.filter(
      (r) =>
        (!providers.length || providers.includes(r.model.provider)) &&
        (!license.length || license.includes(r.model.model_type as License)) &&
        (!comparableOnly || r.comparable) &&
        (!needle || `${r.model.display_name} ${r.model.provider}`.toLowerCase().includes(needle)),
    );
    const order = (r: BoardRow) => selected.indexOf(r.benchmark?.slug ?? "");
    const by: Record<Sort, (a: BoardRow, b: BoardRow) => number> = {
      rank: (a, b) => order(a) - order(b) || a.rank - b.rank,
      price: (a, b) => (blendedPrice(a.model) ?? 1e9) - (blendedPrice(b.model) ?? 1e9),
      latency: (a, b) => (a.avg_latency_ms ?? 1e9) - (b.avg_latency_ms ?? 1e9),
      name: (a, b) => a.model.display_name.localeCompare(b.model.display_name),
    };
    return list.sort(by[sort]);
  }, [allRows, providers, license, comparableOnly, q, sort, selected]);

  const reset = () => {
    setProviders([]);
    setLicense([]);
    setComparableOnly(false);
    setQ("");
  };
  const lastUpdated = allRows.reduce<string | null>((m, r) => (!m || r.evaluated_at > m ? r.evaluated_at : m), null);
  const reference = allRows.find((r) => r.comparable)?.conditions;
  const current = selected.length === 1 ? benchmarks.data?.find((b) => b.slug === selected[0]) : undefined;

  return (
    <>
      <PageHeader
        title="LLM leaderboard"
        meta={
          <MetaLine
            items={[
              [overview.data?.models ?? "—", "models"],
              [overview.data?.benchmarks ?? "—", "benchmarks"],
              [fmtCompact(overview.data?.samples_scored), "answers scored"],
              `Updated ${fmtDate(lastUpdated)}`,
            ]}
          />
        }
        description="Reproducible scores for API and GPU-hosted models. Every number comes from our own runs with a frozen manifest — dataset checksum, prompt version, inference config and evaluator — and missing scores are never interpolated."
        actions={
          <>
            <Link to="/methodology" className={buttonClass("secondary")}>
              <BookOpen className="h-4 w-4" /> Methodology
            </Link>
            <Link to="/experiments/new" className={buttonClass("secondary")}>
              <FlaskConical className="h-4 w-4" /> New run
            </Link>
          </>
        }
      />

      <div className="mb-6 space-y-3">
        {reference && (
          <Notice
            tone="brand"
            icon={<Info className="h-4 w-4" />}
            label="Reference conditions"
            action={<Link to="/methodology">What counts as comparable →</Link>}
          >
            <span className="text-stone-700">{conditionsSummary(reference).split("\n").slice(0, 5).join(" · ")}</span>
          </Notice>
        )}
        {selected.length === 1 && !board.isLoading && <Highlights rows={allRows} />}
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-[16rem_minmax(0,1fr)] lg:gap-5">
        <FilterPanel onReset={reset}>
          <FilterSection title="Benchmark">
            {options.map((b) => (
              <CheckRow
                key={b.slug}
                checked={selected.includes(b.slug)}
                onChange={() => setSelected(selected.includes(b.slug) ? selected.filter((s) => s !== b.slug) : [...selected, b.slug])}
                label={b.name}
                hint={b.duplicate ? b.slug : undefined}
                count={b.num_models}
              />
            ))}
          </FilterSection>
          <FilterSection title="Providers">
            {providerCounts.map(([p, n]) => (
              <CheckRow
                key={p}
                checked={providers.includes(p)}
                onChange={() => setProviders((l) => (l.includes(p) ? l.filter((x) => x !== p) : [...l, p]))}
                label={p}
                count={n}
                icon={<ModelLogo provider={p} size="sm" />}
              />
            ))}
          </FilterSection>
          <FilterSection title="Weights & license">
            {(
              [
                ["proprietary", "Proprietary"],
                ["open_weight", "Open weight"],
              ] as const
            ).map(([v, l]) => (
              <CheckRow
                key={v}
                checked={license.includes(v)}
                onChange={() => setLicense((l) => (l.includes(v) ? l.filter((x) => x !== v) : [...l, v]))}
                label={l}
              />
            ))}
          </FilterSection>
          <FilterSection title="Evidence" hint="Same dataset version, prompt, shots, sample scope and evaluator.">
            <Toggle checked={comparableOnly} onChange={setComparableOnly} label="Comparable only" />
          </FilterSection>
        </FilterPanel>

        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <div className="flex flex-wrap gap-3 p-5 pb-4">
            <SearchInput className="min-w-[16rem] flex-1" value={q} onChange={setQ} placeholder="Search models or providers" />
            <SortSelect<Sort>
              value={sort}
              onChange={setSort}
              options={[
                { value: "rank", label: "Score" },
                { value: "price", label: "Price (low → high)" },
                { value: "latency", label: "Latency" },
                { value: "name", label: "Name" },
              ]}
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 pb-3 text-sm text-stone-600">
            <span>
              <span className="font-semibold text-stone-900">{rows.length}</span> of{" "}
              <span className="font-semibold text-stone-900">{allRows.length}</span> ranked on{" "}
              {current ? (
                <Link className="font-medium text-stone-900 hover:text-brand-700" to={`/benchmarks/${current.slug}`}>
                  {current.name}
                </Link>
              ) : (
                <span className="font-medium text-stone-900">
                  {selected.length} benchmark{selected.length === 1 ? "" : "s"}
                </span>
              )}
            </span>
            <Toggle checked={allRuns} onChange={setAllRuns} label="Show every run (not just best per model)" />
          </div>
          {benchmarks.data?.length && !selected.length ? (
            <div className="p-10 text-center text-sm text-stone-500">Pick one or more benchmarks on the left.</div>
          ) : benchmarks.isLoading || board.isLoading ? (
            <Spinner />
          ) : board.error ? (
            <ErrorState error={board.error} />
          ) : !benchmarks.data?.length ? (
            <div className="p-10 text-center text-sm text-stone-500">
              No benchmarks yet. <Link className="link" to="/datasets">Import MMLU</Link> to get started.
            </div>
          ) : (
            <LeaderboardTable rows={rows} />
          )}
        </div>
      </div>
    </>
  );
}
