import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatusBadge } from "@/components/ui/StatusBadge";
import type { ManifestRunEntry, Run, RunProgress } from "@/lib/api/types";
import { fmtCompact, fmtInt, fmtMs, fmtUsd } from "@/lib/format";

export function RunProgressCard({ run, progress, entry }: { run: Run; progress?: RunProgress; entry?: ManifestRunEntry }) {
  const total = progress?.total || run.total_jobs;
  const done = (progress?.completed ?? 0) + (progress?.failed ?? 0);
  const running = progress?.by_status.running ?? 0;
  const errors = Object.entries(progress?.errors_by_code ?? {});
  const retries = Object.entries(progress?.failed_attempts_by_code ?? {});

  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-base font-semibold text-slate-900">{run.model.display_name}</h3>
            <StatusBadge status={run.status} />
          </div>
          <div className="mt-0.5 text-xs text-slate-500">
            {entry?.deployment.name} ·{" "}
            <span className="font-mono">
              {entry?.inference_config.config_key ? `${entry.inference_config.config_key}@v${entry.inference_config.version}` : entry?.inference_config.name}
            </span>
          </div>
        </div>
        {(run.status === "completed" || run.status === "evaluating") && (
          <Link to={`/runs/${run.id}`} className="link text-sm">
            View results →
          </Link>
        )}
      </div>

      {run.paused_reason && (
        <div className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <span className="font-semibold">Paused: </span>
          {run.paused_reason}
        </div>
      )}
      {run.error && <div className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-800">{run.error}</div>}

      <div className="mt-4">
        <div className="mb-1.5 flex justify-between text-xs text-slate-600">
          <span>
            {fmtInt(done)} / {fmtInt(total)} jobs
            {progress?.failed ? <span className="ml-1 text-rose-600">({progress.failed} failed)</span> : null}
          </span>
          <span className="tabular-nums">{total ? Math.round((done / total) * 100) : 0}%</span>
        </div>
        <ProgressBar total={total} succeeded={progress?.completed ?? 0} failed={progress?.failed ?? 0} running={running} />
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
        <div><dt className="text-slate-500">Tokens in / out</dt><dd className="font-medium tabular-nums">{fmtCompact(progress?.input_tokens)} / {fmtCompact((progress?.output_tokens ?? 0) + (progress?.reasoning_tokens ?? 0))}</dd></div>
        <div><dt className="text-slate-500">Cost so far</dt><dd className="font-medium tabular-nums">{fmtUsd(progress?.cost_usd, 4)}</dd></div>
        <div><dt className="text-slate-500">Avg latency</dt><dd className="font-medium tabular-nums">{fmtMs(progress?.avg_latency_ms)}</dd></div>
        <div><dt className="text-slate-500">p95 latency</dt><dd className="font-medium tabular-nums">{fmtMs(progress?.p95_latency_ms)}</dd></div>
      </dl>

      {(errors.length > 0 || retries.length > 0) && (
        <div className="mt-4 border-t border-slate-100 pt-3 text-xs">
          <div className="mb-1.5 font-semibold text-slate-700">Failure analysis</div>
          <div className="flex flex-wrap gap-1.5">
            {errors.map(([code, n]) => <Badge key={`f-${code}`} tone="red">{code} · {n} failed</Badge>)}
            {retries.map(([code, n]) => <Badge key={`r-${code}`} tone="amber">{code} · {n} attempts</Badge>)}
          </div>
        </div>
      )}
    </Card>
  );
}
