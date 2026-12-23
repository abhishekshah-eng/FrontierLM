import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { inputClass } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { ErrorState, Spinner } from "@/components/ui/States";
import { useBenchmarks, useLeaderboard, useModels } from "@/hooks/queries";
import { fmtContext, fmtUsd } from "@/lib/format";

export function ModelsPage() {
  const models = useModels();
  const benchmarks = useBenchmarks();
  const primary = benchmarks.data?.[0]?.slug;
  const board = useLeaderboard(primary);
  const [q, setQ] = useState("");

  const scoreBySlug = useMemo(
    () => Object.fromEntries((board.data?.rows ?? []).map((r) => [r.model.slug, r])),
    [board.data],
  );
  const list = (models.data ?? []).filter((m) =>
    `${m.display_name} ${m.provider} ${m.slug}`.toLowerCase().includes(q.toLowerCase()),
  );

  return (
    <>
      <PageHeader
        eyebrow="Models directory"
        title="Models"
        description="Every model in the registry. A model's identity is separate from where it runs (deployment) and how it is sampled (inference config)."
        actions={<input className={`${inputClass} w-64`} placeholder="Filter models…" value={q} onChange={(e) => setQ(e.target.value)} />}
      />
      <Card>
        {models.isLoading ? (
          <Spinner />
        ) : models.error ? (
          <ErrorState error={models.error} />
        ) : (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Provider</th>
                  <th>Type</th>
                  <th className="text-right">Context</th>
                  <th className="text-right">Input / 1M</th>
                  <th className="text-right">Output / 1M</th>
                  <th>Deployments</th>
                  <th>{board.data?.benchmark.name ?? "Score"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {list.map((m) => {
                  const row = scoreBySlug[m.slug];
                  return (
                    <tr key={m.id}>
                      <td>
                        <Link to={`/models/${m.slug}`} className="font-semibold text-slate-900 hover:text-brand-700">
                          {m.display_name}
                        </Link>
                        <div className="font-mono text-xs text-slate-400">{m.slug}</div>
                      </td>
                      <td>{m.provider}</td>
                      <td>{m.model_type === "open_weight" ? <Badge tone="violet">Open weight</Badge> : <Badge tone="sky">Proprietary</Badge>}</td>
                      <td className="text-right tabular-nums">{fmtContext(m.context_window)}</td>
                      <td className="text-right tabular-nums">{fmtUsd(m.input_price_per_mtok)}</td>
                      <td className="text-right tabular-nums">{fmtUsd(m.output_price_per_mtok)}</td>
                      <td>
                        <div className="flex flex-wrap gap-1">
                          {m.deployments.map((d) => (
                            <Badge key={d.id} tone={d.credential_configured ? "green" : "amber"} title={d.credential_configured ? "Credential configured" : `Set ${d.credential_ref}`}>
                              {d.pathway.toUpperCase()} · {d.adapter}
                            </Badge>
                          ))}
                        </div>
                      </td>
                      <td>{row ? <ScoreBar score={row.score} width="w-20" size="sm" /> : <span className="text-xs text-slate-400">Not evaluated</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
