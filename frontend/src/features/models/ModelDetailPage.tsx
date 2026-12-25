import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { StatTile } from "@/components/ui/StatTile";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { ProviderLogo } from "@/components/ui/ProviderLogo";
import { BenchmarkLedger } from "@/features/external/BenchmarkLedger";
import { ConfigSummary } from "@/features/configs/ConfigSummary";
import { ConditionsBadge } from "@/features/leaderboard/ConditionsBadge";
import { useInferenceConfigs, useModel, useModels, useModelScores, useProviders } from "@/hooks/queries";
import { providerOf } from "@/lib/models";
import { fmtContext, fmtDate, fmtPct, fmtUsd, matchesQuery } from "@/lib/format";

import { VersionsTable } from "./VersionsTable";

export function ModelDetailPage() {
  const { slug = "" } = useParams();
  const model = useModel(slug);
  const scores = useModelScores(slug);
  const configs = useInferenceConfigs({ model: slug });
  const providers = useProviders();
  const allModels = useModels();
  const [params, setParams] = useSearchParams();
  const [scoreQ, setScoreQ] = useState("");

  if (model.isLoading) return <Spinner />;
  if (model.error) return <ErrorState error={model.error} />;
  const m = model.data!;
  const via = m.deployments.find((d) => d.id === params.get("via")) ?? null;
  const viaProvider = via ? providerOf(via, providers.data ?? []) : null;
  const family = m.family?.trim().toLowerCase();
  const siblings = family ? (allModels.data ?? []).filter((o) => o.id !== m.id && o.family?.trim().toLowerCase() === family) : [];
  const select = (id: string) => setParams(id === via?.id ? {} : { via: id }, { replace: true });

  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            <ModelLogo provider={m.provider} model={`${m.slug} ${m.display_name}`} />
            {m.display_name}
          </span>
        }
        description={m.description || undefined}>
        <div className="mt-3 flex flex-wrap gap-2">
          {viaProvider && (
            <span className="inline-flex items-center gap-1.5 rounded-md border border-brand-200 bg-brand-50/60 py-0.5 pl-1 pr-2 text-xs font-medium text-brand-700">
              <ProviderLogo provider={viaProvider.id} size="sm" />
              via {viaProvider.name}
            </span>
          )}
          <Badge>{m.provider}</Badge>
          {m.model_type === "open_weight" ? <Badge tone="violet">Open weight</Badge> : <Badge tone="sky">Proprietary</Badge>}
          {m.family && <Badge tone="neutral">Family: {m.family}</Badge>}
          <Badge tone="neutral" className="font-mono">{m.slug}</Badge>
        </div>
      </PageHeader>

      <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatTile label="Context window" value={fmtContext(m.context_window)} />
        <StatTile label="Input price" value={fmtUsd(m.input_price_per_mtok)} hint="per 1M tokens" />
        <StatTile label="Output price" value={fmtUsd(m.output_price_per_mtok)} hint="per 1M tokens" />
        <StatTile label="Benchmarks run" value={scores.data?.length ?? "—"} />
      </div>

      <VersionsTable model={m} siblings={siblings} providers={providers.data ?? []} selected={via?.id ?? null} onSelect={select} />

      <div className="mt-6">
        <Card>
          <CardHeader title="Benchmark scores" subtitle="Latest completed evaluation per run. Hover the evidence label for exact conditions." />
          {!!scores.data?.length && <TableToolbar q={scoreQ} onQ={setScoreQ} placeholder="Search benchmarks or experiments" />}
          {scores.isLoading ? (
            <Spinner />
          ) : !scores.data?.length ? (
            <EmptyState title="Not evaluated yet" action={<Link className="link" to="/experiments/new">Run a benchmark →</Link>} />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th>Benchmark</th>
                    <th>Score</th>
                    <th className="text-right">Coverage</th>
                    <th>Conditions</th>
                    <th>Evaluated</th>
                    <th />
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {scores.data
                    .filter((s) => matchesQuery(scoreQ, s.benchmark_name, s.benchmark, s.category, s.experiment_name))
                    .map((s) => (
                    <tr key={s.run_id}>
                      <td>
                        <Link to={`/benchmarks/${s.benchmark}`} className="font-medium text-stone-900 hover:text-brand-700">
                          {s.benchmark_name}
                        </Link>
                        <div className="text-xs text-stone-500">{s.experiment_name}</div>
                      </td>
                      <td><ScoreBar score={s.score} ci={s.ci95} /></td>
                      <td className="text-right tabular-nums">{fmtPct(s.coverage, 0)}</td>
                      <td><ConditionsBadge conditions={s.conditions} comparable /></td>
                      <td className="text-xs">{fmtDate(s.evaluated_at)}</td>
                      <td><Link className="link text-xs" to={`/runs/${s.run_id}`}>Run →</Link></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <BenchmarkLedger slug={m.slug} />

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader title="Capabilities" subtitle="Configs are validated against these" />
          <dl className="grid grid-cols-2 gap-x-3 gap-y-2 p-5 text-sm">
            <dt className="text-stone-500">Thinking</dt>
            <dd className="font-medium">{m.capabilities.thinking ?? "none"}</dd>
            <dt className="text-stone-500">Controlled by</dt>
            <dd className="font-medium">{m.capabilities.thinking_control ?? "—"}</dd>
            <dt className="text-stone-500">Budget range</dt>
            <dd className="font-medium">{m.capabilities.thinking_budget_range?.join("–") ?? "—"}</dd>
            <dt className="text-stone-500">Max output</dt>
            <dd className="font-medium">{m.capabilities.max_output_tokens?.toLocaleString() ?? "—"}</dd>
          </dl>
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader
            title="Inference configs"
            subtitle={<code>{m.slug}--&lt;variant&gt;.yaml</code>}
            actions={<Link className="link text-sm" to={`/configs?model=${m.slug}`}>Manage →</Link>}
          />
          {!configs.data?.length ? (
            <EmptyState title="No configs for this model" action={<Link className="link" to={`/configs?model=${m.slug}`}>Add one →</Link>} />
          ) : (
            <ul className="divide-y divide-stone-100">
              {configs.data.map((c) => (
                <li key={c.id} className="flex flex-wrap items-start justify-between gap-3 px-5 py-3">
                  <div>
                    <div className="text-sm font-medium text-stone-900">
                      {c.name} <Badge tone="brand">v{c.version}</Badge>
                    </div>
                    <div className="font-mono text-xs text-stone-500">{c.config_key}</div>
                  </div>
                  <div className="max-w-md"><ConfigSummary params={c.params} options={c.provider_options} /></div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
