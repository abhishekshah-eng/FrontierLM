import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useExperiment, useExperimentAction, useExperimentProgress } from "@/hooks/queries";
import { fmtDateTime } from "@/lib/format";

import { RunProgressCard } from "./RunProgressCard";

export function ExperimentDetailPage() {
  const { id = "" } = useParams();
  const experiment = useExperiment(id);
  const live = !!experiment.data?.runs.some((r) => ["pending", "running", "evaluating"].includes(r.status));
  const progress = useExperimentProgress(id, live);
  const action = useExperimentAction(id);
  const [showManifest, setShowManifest] = useState(false);

  if (experiment.isLoading) return <Spinner />;
  if (experiment.error) return <ErrorState error={experiment.error} />;
  const e = experiment.data!;
  const m = e.manifest;
  const hasPaused = e.runs.some((r) => r.status === "paused");
  const canPause = e.runs.some((r) => r.status === "running" || r.status === "pending");
  const terminal = ["completed", "failed", "cancelled"].includes(e.status);

  const run = (a: "start" | "pause" | "resume" | "cancel") =>
    action.mutate(a, { onSuccess: () => { experiment.refetch(); progress.refetch(); } });

  return (
    <>
      <PageHeader
        eyebrow={<Link to="/experiments">Experiments</Link>}
        title={e.name}
        actions={
          <>
            {e.status === "draft" && <Button onClick={() => run("start")} loading={action.isPending}>Start</Button>}
            {canPause && <Button variant="secondary" onClick={() => run("pause")} loading={action.isPending}>Pause</Button>}
            {hasPaused && <Button onClick={() => run("resume")} loading={action.isPending}>Resume</Button>}
            {!terminal && <Button variant="danger" onClick={() => run("cancel")} loading={action.isPending}>Cancel</Button>}
          </>
        }
      >
        <div className="mt-2 flex flex-wrap items-center gap-3 text-sm text-slate-600">
          <StatusBadge status={e.status} />
          <span>{m.dataset.name} v{m.dataset.version}</span>
          <span>·</span>
          <span>{m.prompt.slug}@v{m.prompt.version} ({e.protocol.num_shots}-shot)</span>
          <span>·</span>
          <span>{m.evaluator.name}@{m.evaluator.version}</span>
          <span>·</span>
          <span>started {fmtDateTime(e.started_at)}</span>
        </div>
      </PageHeader>
      {action.error && <ErrorState error={action.error} />}

      <div className="grid gap-4 lg:grid-cols-2">
        {e.runs.map((r) => (
          <RunProgressCard key={r.id} run={r} progress={progress.data?.runs.find((p) => p.run_id === r.id)} entry={m.runs[r.id]} />
        ))}
      </div>

      <Card className="mt-6">
        <CardHeader
          title="Reproducibility manifest"
          subtitle={<span className="font-mono">sha256 {e.manifest_checksum.slice(0, 16)}…</span>}
          actions={<Button variant="ghost" size="sm" onClick={() => setShowManifest((s) => !s)}>{showManifest ? "Hide" : "Show"} JSON</Button>}
        />
        <dl className="grid gap-4 p-5 text-sm sm:grid-cols-3">
          <div><dt className="text-xs text-slate-500">Dataset checksum</dt><dd className="truncate font-mono text-xs">{m.dataset.checksum}</dd></div>
          <div><dt className="text-xs text-slate-500">Source revision</dt><dd className="truncate font-mono text-xs">{m.dataset.source_revision}</dd></div>
          <div><dt className="text-xs text-slate-500">Prompt checksum</dt><dd className="truncate font-mono text-xs">{m.prompt.checksum}</dd></div>
          <div><dt className="text-xs text-slate-500">Split · samples</dt><dd className="text-xs">{e.protocol.split} · {e.protocol.max_samples_per_subset ? `≤${e.protocol.max_samples_per_subset}/subject, seed ${e.protocol.sample_seed}` : "full set"}</dd></div>
          <div><dt className="text-xs text-slate-500">Max attempts</dt><dd className="text-xs">{e.protocol.max_attempts}</dd></div>
          <div><dt className="text-xs text-slate-500">Platform</dt><dd className="text-xs">v{m.platform_version} · manifest schema {m.schema_version}</dd></div>
        </dl>
        {showManifest && <pre className="code-block mx-5 mb-5 max-h-[32rem] overflow-auto">{JSON.stringify(m, null, 2)}</pre>}
      </Card>
    </>
  );
}
