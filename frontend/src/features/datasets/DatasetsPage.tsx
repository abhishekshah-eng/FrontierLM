import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { inputClass } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useDatasetSamples, useDatasets, useImportDataset, useLoaders } from "@/hooks/queries";
import type { Dataset } from "@/lib/api/types";
import { fmtDateTime, fmtInt, humanize } from "@/lib/format";

function SamplePreview({ dataset }: { dataset: Dataset }) {
  const ready = dataset.versions.find((v) => v.status === "ready");
  const [split, setSplit] = useState("test");
  const [subset, setSubset] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 10;
  const samples = useDatasetSamples(dataset.slug, ready?.version, { split, subset, limit, offset });
  if (!ready) return null;

  return (
    <Card>
      <CardHeader
        title={`Preview · ${dataset.name} v${ready.version}`}
        actions={
          <>
            <select className={`${inputClass} w-32`} value={split} onChange={(e) => { setSplit(e.target.value); setOffset(0); }}>
              {Object.keys(ready.splits).map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <select className={`${inputClass} w-56`} value={subset} onChange={(e) => { setSubset(e.target.value); setOffset(0); }}>
              <option value="">All subjects</option>
              {Object.keys(ready.subsets).sort().map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
            </select>
          </>
        }
      />
      {samples.isLoading ? (
        <Spinner />
      ) : samples.error ? (
        <ErrorState error={samples.error} />
      ) : (
        <>
          <ul className="divide-y divide-slate-100">
            {samples.data!.items.map((s) => (
              <li key={s.id} className="px-5 py-4 text-sm">
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <Badge tone="neutral" className="font-mono">{s.external_id}</Badge>
                  <Badge>{humanize(s.subset ?? "")}</Badge>
                  <Badge tone="brand">{s.category}</Badge>
                </div>
                <p className="text-slate-900">{s.input.question}</p>
                <ol className="mt-2 grid gap-1 sm:grid-cols-2">
                  {(s.input.choices ?? []).map((c, i) => (
                    <li key={i} className={`rounded-md px-2 py-1 ${"ABCD"[i] === s.reference.answer ? "bg-emerald-50 font-medium text-emerald-800" : "bg-slate-50"}`}>
                      {"ABCD"[i]}. {c}
                    </li>
                  ))}
                </ol>
              </li>
            ))}
          </ul>
          <Pagination total={samples.data!.total} limit={limit} offset={offset} onChange={setOffset} />
        </>
      )}
    </Card>
  );
}

export function DatasetsPage() {
  const datasets = useDatasets();
  const loaders = useLoaders();
  const importer = useImportDataset();
  const [selected, setSelected] = useState<string>("");

  useEffect(() => {
    if (!selected && datasets.data?.length) setSelected(datasets.data[0].slug);
  }, [datasets.data, selected]);

  const imported = new Set(datasets.data?.map((d) => d.slug));
  const current = datasets.data?.find((d) => d.slug === selected);

  return (
    <>
      <PageHeader
        eyebrow="Dataset management"
        title="Datasets"
        description="Public benchmarks are imported from their source, normalized, checksummed and stored as immutable versions (Parquet in object storage, samples in Postgres). Re-importing identical content reuses the existing version."
      />

      <div className="mb-6 grid gap-4 md:grid-cols-2">
        {loaders.data?.map((l) => (
          <Card key={l.slug} className="flex flex-col p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">{l.name}</h2>
              <Badge tone="brand">{humanize(l.category)}</Badge>
            </div>
            <p className="mt-1 flex-1 text-sm text-slate-600">{l.description}</p>
            <div className="mt-3 flex items-center justify-between">
              <span className="text-xs text-slate-500">{humanize(l.task_type)} · evaluator {l.default_evaluator}</span>
              <Button size="sm" variant={imported.has(l.slug) ? "secondary" : "primary"} loading={importer.isPending} onClick={() => importer.mutate(l.slug)}>
                {imported.has(l.slug) ? "Re-import (new snapshot)" : "Import"}
              </Button>
            </div>
          </Card>
        ))}
      </div>
      {importer.error && <ErrorState error={importer.error} />}

      <Card className="mb-6">
        <CardHeader title="Versions" />
        {datasets.isLoading ? (
          <Spinner />
        ) : !datasets.data?.length ? (
          <EmptyState title="No datasets imported" description="Import MMLU above to get started." />
        ) : (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Dataset</th>
                  <th>Version</th>
                  <th>Status</th>
                  <th className="text-right">Samples</th>
                  <th>Splits</th>
                  <th>Source revision</th>
                  <th>Checksum</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datasets.data.flatMap((d) =>
                  d.versions.map((v) => (
                    <tr key={v.id} className={selected === d.slug ? "bg-brand-50/30" : ""} onClick={() => setSelected(d.slug)}>
                      <td className="font-medium">{d.name}</td>
                      <td>v{v.version}</td>
                      <td>
                        <StatusBadge status={v.status} />
                        {v.error && <div className="mt-1 max-w-xs truncate text-xs text-rose-600" title={v.error}>{v.error}</div>}
                      </td>
                      <td className="text-right tabular-nums">{fmtInt(v.num_samples)}</td>
                      <td className="text-xs">{Object.entries(v.splits).map(([k, n]) => `${k} ${fmtInt(n)}`).join(" · ")}</td>
                      <td className="font-mono text-xs" title={v.source_revision ?? ""}>{v.source_revision?.slice(0, 10) ?? "—"}</td>
                      <td className="font-mono text-xs" title={v.checksum ?? ""}>{v.checksum?.slice(0, 12) ?? "—"}</td>
                      <td className="text-xs">{fmtDateTime(v.created_at)}</td>
                    </tr>
                  )),
                )}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {current && <SamplePreview dataset={current} />}
    </>
  );
}
