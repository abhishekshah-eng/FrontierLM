import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatTile } from "@/components/ui/StatTile";
import type { RunUsage } from "@/lib/api/types";
import { fmtCompact, fmtInt, fmtMs, fmtUsd } from "@/lib/format";

const fmtDuration = (s: number | null) => {
  if (s === null) return "—";
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60);
  return m < 60
    ? `${m}m ${Math.round(s % 60)}s`
    : `${Math.floor(m / 60)}h ${m % 60}m`;
};
const avg = (v: number | null) => (v === null ? "—" : fmtInt(Math.round(v)));

/** Progress, tokens, cost, latency and throughput of a run: raw usage, no scoring. */
export function RunUsageTiles({ u }: { u: RunUsage }) {
  const done =
    (u.by_status.succeeded ?? 0) +
    (u.by_status.failed ?? 0) +
    (u.by_status.cancelled ?? 0);
  const failed = u.by_status.failed ?? 0;
  const out = u.output_tokens + u.reasoning_tokens;
  const priced =
    u.price.input_per_mtok !== null && u.price.output_per_mtok !== null;
  return (
    <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      <div className="rounded-lg border border-line bg-white px-4 py-3">
        <div className="text-xs text-stone-500">Responses</div>
        <div className="mt-1 text-2xl font-semibold tabular-nums tracking-tight text-stone-900">
          {fmtInt(u.responses)}
          <span className="text-base font-normal text-stone-500">
            {" "}
            / {fmtInt(u.total)}
          </span>
        </div>
        <div className="mt-1.5">
          <ProgressBar
            total={u.total}
            succeeded={u.by_status.succeeded ?? 0}
            failed={failed}
            running={u.by_status.running ?? 0}
          />
        </div>
        <div className="mt-1 text-xs text-stone-500">
          {failed ? (
            <span className="text-rose-700">{failed} failed</span>
          ) : (
            "no failures"
          )}
          {u.total - done > 0 && ` · ${u.total - done} to go`}
        </div>
      </div>
      <StatTile
        label="Input tokens"
        value={fmtCompact(u.input_tokens)}
        hint={`${avg(u.avg_input_tokens)} per record (prompt + image)`}
      />
      <StatTile
        label="Output tokens"
        value={fmtCompact(out)}
        hint={`${avg(u.avg_output_tokens)} answer + ${avg(u.avg_reasoning_tokens)} thinking per record`}
      />
      <StatTile
        label="Cost"
        value={priced ? fmtUsd(u.cost_usd ?? 0, 4) : "—"}
        hint={
          priced
            ? `${fmtUsd(u.avg_cost_usd, 5)} per record${u.total > u.responses && u.projected_cost_usd !== null ? ` · ~${fmtUsd(u.projected_cost_usd, 3)} for all` : ""}`
            : "model has no prices set"
        }
      />
      <StatTile
        label="Latency p50 / p95"
        value={u.latency_p50_ms === null ? "—" : fmtMs(u.latency_p50_ms)}
        hint={`p95 ${fmtMs(u.latency_p95_ms)} · max ${fmtMs(u.latency_max_ms)}`}
      />
      <StatTile
        label="Duration"
        value={fmtDuration(u.duration_s)}
        hint={
          u.throughput_per_min
            ? `${u.throughput_per_min.toFixed(1)} records / min`
            : undefined
        }
      />
    </div>
  );
}
