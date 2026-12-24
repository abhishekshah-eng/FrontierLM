import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { StatTile } from "@/components/ui/StatTile";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { ConfigSummary } from "@/features/configs/ConfigSummary";
import { ConditionsBadge } from "@/features/leaderboard/ConditionsBadge";
import { taskLabel } from "@/features/datasets/taskTypes";
import { useInferenceConfigs, useModel, useModelScores, usePrompts } from "@/hooks/queries";
import { fmtContext, fmtDate, fmtPct, fmtUsd, matchesQuery } from "@/lib/format";

export function ModelDetailPage() {
  const { slug = "" } = useParams();
  const model = useModel(slug);
  const scores = useModelScores(slug);
  const configs = useInferenceConfigs({ model: slug });
  const prompts = usePrompts();
  const [scoreQ, setScoreQ] = useState("");

  if (model.isLoading) return <Spinner />;
  if (model.error) return <ErrorState error={model.error} />;
  const m = model.data!;
  const modelPrompts = (prompts.data ?? []).filter((p) => p.model?.slug === m.slug);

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

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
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

        <Card>
          <CardHeader title="Deployments" subtitle="Where this model is served" />
          <ul className="divide-y divide-stone-100">
            {m.deployments.map((d) => (
              <li key={d.id} className="px-5 py-3 text-sm">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-stone-900">{d.name}</span>
                  <Badge tone={d.pathway === "gpu" ? "violet" : "sky"}>{d.pathway.toUpperCase()}</Badge>
                </div>
                <dl className="mt-1.5 grid grid-cols-2 gap-x-3 gap-y-0.5 text-xs text-stone-500">
                  <dt>Adapter</dt><dd className="font-mono text-stone-700">{d.adapter}</dd>
                  <dt>Provider ID</dt><dd className="truncate font-mono text-stone-700">{d.provider_model_id}</dd>
                  <dt>Rate limit</dt><dd className="text-stone-700">{d.rate_limit_rpm ? `${d.rate_limit_rpm} RPM` : "none"}</dd>
                  <dt>Credential</dt>
                  <dd className={d.credential_configured ? "text-emerald-700" : "text-amber-700"}>
                    {d.credential_ref ? (d.credential_configured ? `${d.credential_ref} ✓` : `${d.credential_ref} missing`) : "not required"}
                  </dd>
                </dl>
              </li>
            ))}
          </ul>
        </Card>
      </div>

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
        <Card className="lg:col-span-3">
          <CardHeader
            title="Prompts"
            subtitle="Prompts written for this model"
            actions={
              <>
                <Link
                  className="link text-sm"
                  to={`/prompts/new?model=${m.slug}`}
                >
                  New prompt
                </Link>
                <Link className="link text-sm" to={`/prompts?model=${m.slug}`}>
                  Manage →
                </Link>
              </>
            }
          />
          {!modelPrompts.length ? (
            <EmptyState
              title="No prompts for this model"
              description="Experiments use prompts that work with any model unless you add one here."
              action={
                <Link className="link" to={`/prompts/new?model=${m.slug}`}>
                  New prompt →
                </Link>
              }
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th>Prompt</th>
                    <th>Task</th>
                    <th className="text-right">Version</th>
                    <th className="text-right">Experiments</th>
                  </tr>
                </thead>
                <tbody>
                  {modelPrompts.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <Link
                          className="font-medium text-stone-900 hover:text-brand-700"
                          to={`/prompts/${p.slug}`}
                        >
                          {p.name}
                        </Link>
                      </td>
                      <td>
                        <Badge tone="brand">{taskLabel(p.task_type)}</Badge>
                      </td>
                      <td className="text-right tabular-nums">
                        v{p.versions[0]?.version ?? 0}
                      </td>
                      <td className="text-right tabular-nums">
                        {p.versions.reduce((n, v) => n + v.experiments, 0) ||
                          "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
