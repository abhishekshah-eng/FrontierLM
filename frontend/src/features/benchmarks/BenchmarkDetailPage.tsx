import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { StatTile } from "@/components/ui/StatTile";
import { ErrorState, Spinner } from "@/components/ui/States";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { LeaderboardTable } from "@/features/leaderboard/LeaderboardTable";
import { useDatasets, useLeaderboard } from "@/hooks/queries";
import { fmtInt, fmtScore, humanize, matchesQuery } from "@/lib/format";

export function BenchmarkDetailPage() {
  const { slug = "" } = useParams();
  const [allRuns, setAllRuns] = useState(false);
  const [q, setQ] = useState("");
  const board = useLeaderboard(slug, allRuns);
  const datasets = useDatasets();
  const dataset = datasets.data?.find((d) => d.slug === slug);
  const version = dataset?.versions.find((v) => v.status === "ready");

  if (board.isLoading) return <Spinner />;
  if (board.error) return <ErrorState error={board.error} />;
  const b = board.data!.benchmark;

  return (
    <>
      <PageHeader
        title={b.name}
        description={b.description}
        actions={
          <Link to="/experiments/new" className="rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-brand-700">
            Run on {b.name}
          </Link>
        }
      >
        <div className="mt-3 flex flex-wrap gap-2">
          <Badge tone="brand">{humanize(b.category)}</Badge>
          <Badge>{humanize(b.task_type)}</Badge>
          {dataset?.source?.repo && <Badge tone="neutral">Source: {dataset.source.repo}</Badge>}
          {dataset?.source?.license && <Badge tone="neutral">License: {dataset.source.license}</Badge>}
        </div>
      </PageHeader>

      <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatTile label="Models evaluated" value={b.num_models} />
        <StatTile label="Top score" value={fmtScore(b.top_score)} hint={b.top_model} />
        <StatTile label="Test questions" value={fmtInt(version?.splits?.test)} hint={version && `dataset v${version.version}`} />
        <StatTile label="Subjects" value={version ? Object.keys(version.subsets).length : "—"} />
      </div>

      <Card>
        <CardHeader
          title="Leaderboard"
          subtitle="Latest completed evaluation per model. Toggle to see every run."
          actions={
            <label className="flex items-center gap-2 text-sm text-stone-600">
              <input type="checkbox" checked={allRuns} onChange={(e) => setAllRuns(e.target.checked)} />
              Show all runs
            </label>
          }
        />
        <TableToolbar q={q} onQ={setQ} placeholder="Search models, providers or experiments" />
        <LeaderboardTable
          rows={board.data!.rows.filter((r) => matchesQuery(q, r.model.display_name, r.model.provider, r.model.slug, r.experiment_name))}
        />
      </Card>
    </>
  );
}
