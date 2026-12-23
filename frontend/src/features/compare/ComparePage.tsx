import { useQueries } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Card, CardHeader } from "@/components/ui/Card";
import { SearchInput } from "@/components/ui/SearchInput";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { EmptyState, Spinner } from "@/components/ui/States";
import { queryKeys, useBenchmarks, useLeaderboard } from "@/hooks/queries";
import { runsApi } from "@/lib/api/endpoints";
import { fmtScore, humanize, matchesQuery } from "@/lib/format";

const MAX = 4;
const COLORS = ["text-brand-700", "text-emerald-700", "text-violet-700", "text-amber-700"];

export function ComparePage() {
  const [params, setParams] = useSearchParams();
  const benchmarks = useBenchmarks();
  const benchmark = params.get("benchmark") ?? benchmarks.data?.[0]?.slug;
  const board = useLeaderboard(benchmark);
  const selected = (params.get("runs") ?? "").split(",").filter(Boolean);
  const [filter, setFilter] = useState("");
  const [subjectQ, setSubjectQ] = useState("");

  useEffect(() => {
    // Default: compare the top two models.
    if (!params.get("runs") && board.data && board.data.rows.length >= 1) {
      setParams({ benchmark: board.data.benchmark.slug, runs: board.data.rows.slice(0, 2).map((r) => r.run_id).join(",") }, { replace: true });
    }
  }, [board.data, params, setParams]);

  const runs = useQueries({
    queries: selected.map((id) => ({ queryKey: queryKeys.run(id), queryFn: () => runsApi.get(id) })),
  });

  const toggle = (runId: string) => {
    const next = selected.includes(runId) ? selected.filter((r) => r !== runId) : [...selected, runId].slice(-MAX);
    setParams({ benchmark: benchmark ?? "", runs: next.join(",") });
  };

  const details = runs.map((r) => r.data).filter(Boolean);
  const subsets = useMemo(() => {
    const keys = new Set<string>();
    details.forEach((d) => Object.keys(d!.evaluation?.metrics.by_subset ?? {}).forEach((k) => keys.add(k)));
    return [...keys].sort();
  }, [details]);
  const categories = useMemo(() => {
    const keys = new Set<string>();
    details.forEach((d) => Object.keys(d!.evaluation?.metrics.by_category ?? {}).forEach((k) => keys.add(k)));
    return [...keys].sort();
  }, [details]);

  const pct = (v: number | null | undefined) => (v === null || v === undefined ? null : v * 100);

  return (
    <>
      <PageHeader
        title="Compare models"
        description={`Pick up to ${MAX} models to compare overall, per category and per subject on the same benchmark.`}
      />
      <div className="grid gap-6 lg:grid-cols-4">
        <Card className="lg:col-span-1">
          <CardHeader title="Models" subtitle={board.data?.benchmark.name} />
          <div className="p-3">
            <SearchInput className="mb-2" size="md" value={filter} onChange={setFilter} placeholder="Search models" shortcut={false} />
            <ul className="space-y-1">
              {(board.data?.rows ?? [])
                .filter((r) => matchesQuery(filter, r.model.display_name, r.model.provider, r.experiment_name))
                .map((r) => (
                  <li key={r.run_id}>
                    <label className="flex cursor-pointer items-center justify-between gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-stone-50">
                      <span className="flex items-center gap-2">
                        <input type="checkbox" checked={selected.includes(r.run_id)} onChange={() => toggle(r.run_id)} />
                        {r.model.display_name}
                      </span>
                      <span className="tabular-nums text-xs text-stone-500">{fmtScore(r.score)}</span>
                    </label>
                  </li>
                ))}
            </ul>
          </div>
        </Card>

        <div className="space-y-6 lg:col-span-3">
          {!selected.length ? (
            <Card><EmptyState title="Select models to compare" description="Choose at least one model from the list." /></Card>
          ) : runs.some((r) => r.isLoading) ? (
            <Spinner />
          ) : (
            <>
              <Card>
                <CardHeader title="Overview" />
                <div className="overflow-x-auto">
                  <table className="table-base">
                    <thead>
                      <tr>
                        <th>Metric</th>
                        {details.map((d, i) => (
                          <th key={d!.run.id} className={COLORS[i]}>
                            <Link to={`/runs/${d!.run.id}`}>{d!.run.model.display_name}</Link>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-stone-100">
                      <tr>
                        <td className="font-medium">Overall accuracy</td>
                        {details.map((d) => <td key={d!.run.id}><ScoreBar score={pct(d!.evaluation?.metrics.accuracy)} ci={d!.evaluation?.metrics.ci95?.map((x) => x * 100) as [number, number] | undefined} width="w-24" /></td>)}
                      </tr>
                      <tr>
                        <td className="font-medium">Macro (subject avg)</td>
                        {details.map((d) => <td key={d!.run.id}><ScoreBar score={pct(d!.evaluation?.metrics.macro_accuracy)} width="w-24" /></td>)}
                      </tr>
                      {categories.map((c) => (
                        <tr key={c}>
                          <td className="pl-8 text-stone-500">{c}</td>
                          {details.map((d) => <td key={d!.run.id}><ScoreBar size="sm" score={pct(d!.evaluation?.metrics.by_category[c]?.accuracy)} width="w-24" /></td>)}
                        </tr>
                      ))}
                      <tr>
                        <td className="font-medium">Prompt · shots</td>
                        {details.map((d) => <td key={d!.run.id} className="text-xs">{d!.prompt.slug}@v{d!.prompt.version} · {d!.protocol.num_shots}-shot</td>)}
                      </tr>
                    </tbody>
                  </table>
                </div>
              </Card>

              <Card>
                <CardHeader title="Per subject" subtitle="Largest spread first" />
                <TableToolbar q={subjectQ} onQ={setSubjectQ} placeholder="Search subjects" />
                <div className="max-h-[36rem] overflow-auto">
                  <table className="table-base">
                    <thead className="sticky top-0">
                      <tr>
                        <th>Subject</th>
                        {details.map((d, i) => <th key={d!.run.id} className={COLORS[i]}>{d!.run.model.display_name}</th>)}
                        <th className="text-right">Spread</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-stone-100">
                      {subsets
                        .filter((s) => matchesQuery(subjectQ, s, humanize(s)))
                        .map((s) => {
                          const vals = details.map((d) => pct(d!.evaluation?.metrics.by_subset[s]?.accuracy));
                          const nums = vals.filter((v): v is number => v !== null);
                          return { s, vals, spread: nums.length > 1 ? Math.max(...nums) - Math.min(...nums) : 0 };
                        })
                        .sort((a, b) => b.spread - a.spread)
                        .map(({ s, vals, spread }) => (
                          <tr key={s}>
                            <td>{humanize(s)}</td>
                            {vals.map((v, i) => <td key={i}><ScoreBar size="sm" score={v} width="w-20" /></td>)}
                            <td className="text-right tabular-nums text-xs text-stone-500">{fmtScore(spread)}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            </>
          )}
        </div>
      </div>
    </>
  );
}
