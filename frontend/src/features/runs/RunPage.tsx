import { useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { StatTile } from "@/components/ui/StatTile";
import { ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ConfigSummary } from "@/features/configs/ConfigSummary";
import { useDatasets, useRescore, useRun, useRunUsage } from "@/hooks/queries";
import { fmtCompact, fmtMs, fmtPct, fmtScore, fmtUsd } from "@/lib/format";

import { ResponsesTable } from "./ResponsesTable";
import { RunUsageTiles } from "./RunUsageTiles";
import { SampleInspector } from "./SampleInspector";
import { SubjectBreakdown } from "./SubjectBreakdown";

const pct = (v: number | null | undefined) => (v === null || v === undefined ? null : v * 100);

export function RunPage() {
  const { id = "" } = useParams();
  const run = useRun(id);
  const datasets = useDatasets();
  const rescore = useRescore(id);
  const live = ["pending", "running", "paused"].includes(run.data?.run.status ?? "");
  const usage = useRunUsage(id, live);
  const [subset, setSubset] = useState("");
  const [showScores, setShowScores] = useState(false);
  const inspectorRef = useRef<HTMLDivElement>(null);

  if (run.isLoading) return <Spinner />;
  if (run.error) return <ErrorState error={run.error} />;
  const d = run.data!;
  const metrics = d.evaluation?.metrics;
  const version = datasets.data?.find((x) => x.slug === d.dataset.slug)?.versions.find((v) => v.version === d.dataset.version);
  const subsetCategory = Object.fromEntries(Object.entries(version?.subsets ?? {}).map(([k, v]) => [k, v.category]));
  const cfg = d.manifest_entry.inference_config;

  const selectSubset = (s: string) => {
    setSubset(s);
    inspectorRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <>
      <PageHeader
        meta={<Link className="link" to={`/experiments/${d.run.experiment_id}`}>← {d.experiment_name}</Link>}
        title={
          <span className="flex flex-wrap items-center gap-3">
            <Link to={`/models/${d.manifest_entry.model.slug}`} className="hover:text-brand-700">{d.run.model.display_name}</Link>
            <span className="text-stone-300">on</span>
            <Link to={`/benchmarks/${d.dataset.slug}`} className="hover:text-brand-700">{d.dataset.name}</Link>
          </span>
        }
        actions={
          d.run.status === "completed" && (
            <Button variant="secondary" loading={rescore.isPending} onClick={() => rescore.mutate(undefined)} title="Re-run the evaluator on stored outputs — no new API calls">
              Re-score
            </Button>
          )
        }
      >
        <div className="mt-3 flex flex-wrap gap-2">
          <StatusBadge status={d.run.status} />
          <Badge tone="neutral">{d.prompt.slug}@v{d.prompt.version}</Badge>
          <Badge tone="neutral">{d.protocol.num_shots}-shot</Badge>
          <Link to={cfg.config_key ? `/configs?model=${d.manifest_entry.model.slug}` : "#"}>
            <Badge tone="brand" className="font-mono">{cfg.config_key ? `${cfg.config_key}@v${cfg.version}` : cfg.name}</Badge>
          </Link>
          <ConfigSummary params={cfg.params} options={cfg.provider_options ? { [d.manifest_entry.deployment.adapter]: cfg.provider_options[d.manifest_entry.deployment.adapter] ?? {} } : undefined} />
          {d.evaluation && <Badge tone="violet">{d.evaluation.evaluator}@{d.evaluation.evaluator_version}</Badge>}
        </div>
      </PageHeader>

      {usage.data && <RunUsageTiles u={usage.data} />}
      <div className="mb-6">
        <ResponsesTable runId={id} live={live} />
      </div>

      {metrics && (
        <div className="mb-6">
          <button className="link text-sm" onClick={() => setShowScores((v) => !v)}>
            {showScores ? "Hide scores" : `Show scores (${d.evaluation?.evaluator ?? "evaluator"})`}
          </button>
        </div>
      )}

      {metrics && showScores && (
        <>
          <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-6">
            <div className="col-span-2 rounded-xl border border-stone-200 bg-white px-4 py-3 shadow-sm">
              <div className="text-xs font-medium text-stone-500">Accuracy</div>
              <div className="mt-1 text-3xl font-bold tabular-nums tracking-tight">{fmtScore(pct(metrics.accuracy))}</div>
              <div className="text-xs text-stone-500">
                95% CI {fmtScore(pct(metrics.ci95?.[0]))}–{fmtScore(pct(metrics.ci95?.[1]))} · {metrics.correct}/{metrics.answered} correct
              </div>
            </div>
            <StatTile label="Macro (subject mean)" value={fmtScore(pct(metrics.macro_accuracy))} />
            <StatTile label="Coverage" value={fmtPct(metrics.coverage, 1)} hint={metrics.inference_failed ? `${metrics.inference_failed} without output` : "all answered"} />
            <StatTile label="Unparsable" value={fmtPct(metrics.invalid_rate, 1)} hint={`${metrics.invalid} outputs`} />
            <StatTile label="Cost" value={fmtUsd(metrics.usage?.cost_usd, 4)} hint={`${fmtCompact(metrics.usage?.input_tokens)} in · ${fmtCompact((metrics.usage?.output_tokens ?? 0) + (metrics.usage?.reasoning_tokens ?? 0))} out`} />
          </div>

          <div className="mb-6 grid gap-6 lg:grid-cols-3">
            <Card>
              <CardHeader title="By category" />
              <ul className="space-y-3 p-5">
                {Object.entries(metrics.by_category).map(([c, g]) => (
                  <li key={c}>
                    <div className="mb-1 flex justify-between text-sm">
                      <span className="font-medium text-stone-700">{c}</span>
                      <span className="text-xs text-stone-500">n={g.answered}</span>
                    </div>
                    <ScoreBar score={pct(g.accuracy)} ci={g.ci95 ? [g.ci95[0] * 100, g.ci95[1] * 100] : null} width="w-full" />
                  </li>
                ))}
              </ul>
              <div className="border-t border-stone-100 px-5 py-3 text-xs text-stone-500">
                Latency p50 {fmtMs(metrics.usage?.p50_latency_ms)} · p95 {fmtMs(metrics.usage?.p95_latency_ms)}
              </div>
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader title="By subject" subtitle="Click a subject to inspect its samples" />
              <SubjectBreakdown bySubset={metrics.by_subset} subsetCategory={subsetCategory} onSelect={selectSubset} />
            </Card>
          </div>
        </>
      )}

      {metrics && showScores && (
        <div ref={inspectorRef}>
          <Card>
            <CardHeader title="Sample inspector" subtitle="Every question, the exact prompt, the raw output and how it was scored" />
            <SampleInspector runId={id} subset={subset} onSubsetChange={setSubset} subsets={Object.keys(metrics?.by_subset ?? {}).sort()} />
          </Card>
        </div>
      )}
    </>
  );
}
