import { Download, FlaskConical, GitBranch, Shuffle, Upload } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { Button, buttonClass } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";
import { Tabs } from "@/components/ui/Tabs";
import { useCollections, useDataset, useDatasetSamples } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { exportUrl, importsApi } from "@/lib/api/endpoints";
import type { DatasetVersion } from "@/lib/api/types";
import { fmtDateTime, fmtInt, humanize, matchesQuery } from "@/lib/format";

import { AssetMapTab } from "./explorer/AssetMapTab";
import { FilesTab } from "./explorer/FilesTab";
import { SampleBody } from "./SampleView";
import { SOURCE_LABEL, SourceLogo, sourceDetail, sourceKind } from "./SourceLogo";
import { MODALITY_LABEL, taskLabel } from "./taskTypes";

/** One-line text for a JSON value in a table cell (the full record opens on click). */
const cell = (v: Record<string, unknown>) => {
  const vals = Object.values(v ?? {});
  const one = vals.length === 1 ? vals[0] : v;
  return typeof one === "string" ? one : JSON.stringify(one);
};

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2 text-sm">
      <dt className="shrink-0 text-stone-500">{label}</dt>
      <dd className="min-w-0 text-right text-stone-900">{children}</dd>
    </div>
  );
}

function Provenance({ v }: { v: DatasetVersion }) {
  const p = (v.import_options ?? {}) as Record<string, any>;
  const s = p.sampling as Record<string, any> | undefined;
  return (
    <Card>
      <CardHeader title="Provenance" subtitle="Everything needed to reproduce this version." />
      <dl className="divide-y divide-line px-5">
        <Row label="Checksum">
          <span className="font-mono text-xs" title={v.checksum ?? ""}>{v.checksum?.slice(0, 16) ?? "—"}</span>
        </Row>
        <Row label="Source revision">
          <span className="font-mono text-xs" title={v.source_revision ?? ""}>{v.source_revision?.slice(0, 16) ?? "—"}</span>
        </Row>
        {p.files?.length > 0 && (
          <Row label="Files">
            <div className="space-y-0.5">
              {p.files.slice(0, 4).map((f: any, i: number) => (
                <div key={f.name ?? f.path ?? i} className="truncate font-mono text-xs" title={f.sha256}>
                  {f.name ?? f.path}
                </div>
              ))}
              {p.files.length > 4 && <div className="text-xs text-stone-500">+{p.files.length - 4} more</div>}
            </div>
          </Row>
        )}
        <Row label="Sampling">
          {s?.enabled ? (
            <span>
              {s.size_mode === "percent" ? `${s.size}%` : fmtInt(s.size)} · {s.method}
              {s.stratify_by?.length ? ` · by ${s.stratify_by.join(", ")}` : ""}
            </span>
          ) : (
            "Full dataset"
          )}
        </Row>
        {s?.enabled && (
          <Row label="Seed">
            <span className="font-mono text-xs">{s.seed_used ?? s.seed ?? "—"}</span>
          </Row>
        )}
        {p.normalizer_version && (
          <Row label="Normalizer">
            <span className="font-mono text-xs">v{p.normalizer_version}</span>
          </Row>
        )}
        {v.import_id && (
          <Row label="Import">
            <Link className="link" to={`/imports/${v.import_id}`}>
              View report →
            </Link>
          </Row>
        )}
        <Row label="Storage">
          <span className="block max-w-[14rem] truncate font-mono text-xs" title={v.storage_uri ?? ""}>
            {v.storage_uri ?? "—"}
          </span>
        </Row>
      </dl>
    </Card>
  );
}

export function DatasetDetailPage() {
  const { slug = "" } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const dataset = useDataset(slug);
  const collections = useCollections();
  type Tab = "samples" | "files" | "assets";
  const tab = (["files", "assets"].includes(params.get("tab") ?? "") ? params.get("tab") : "samples") as Tab;
  const setTab = (t: Tab) =>
    setParams((p) => {
      const next = new URLSearchParams(p);
      next.delete("status");
      if (t === "samples") next.delete("tab");
      else next.set("tab", t);
      return next;
    }, { replace: true });
  const versions = useMemo(() => [...(dataset.data?.versions ?? [])].sort((a, b) => b.version - a.version), [dataset.data]);
  const ready = versions.filter((v) => v.status === "ready");
  const vParam = Number(params.get("v")) || undefined;
  const current = versions.find((v) => v.version === vParam) ?? ready[0] ?? versions[0];

  const [q, setQ] = useState("");
  const [openRow, setOpenRow] = useState<string | null>(null);
  const [split, setSplit] = useState("");
  const [subset, setSubset] = useState("");
  const [offset, setOffset] = useState(0);
  const [versionQ, setVersionQ] = useState("");
  const [deriving, setDeriving] = useState(false);
  const [deriveError, setDeriveError] = useState<string | null>(null);
  const limit = 20;
  const query = useDebounced(q);
  useEffect(() => setOffset(0), [query, split, subset, current?.version]);
  const samples = useDatasetSamples(slug, current?.status === "ready" ? current.version : undefined, {
    q: query,
    split,
    subset,
    limit,
    offset,
  });

  if (dataset.isLoading) return <Spinner />;
  if (dataset.error) return <ErrorState error={dataset.error} />;
  const d = dataset.data!;
  const kind = sourceKind(d.source);
  const hasSubsets = !!current && Object.keys(current.subsets).length > 0;
  const collection = d.collection_id ? collections.data?.find((c) => c.id === d.collection_id) : undefined;
  const parent = d.parent_id ? collection?.datasets.find((x) => x.id === d.parent_id) : undefined;
  const children = collection?.datasets.filter((x) => x.parent_id === d.id) ?? [];

  const derive = async () => {
    if (!current) return;
    setDeriving(true);
    setDeriveError(null);
    try {
      const imp = await importsApi.create({ type: "dataset_version", dataset_slug: d.slug, version: current.version });
      navigate(`/imports/${imp.id}`);
    } catch (e) {
      setDeriveError((e as Error).message);
      setDeriving(false);
    }
  };

  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            <SourceLogo kind={kind} /> {d.name}
          </span>
        }
        meta={
          <MetaLine
            items={[
              taskLabel(d.task_type),
              MODALITY_LABEL[d.modality] ?? d.modality,
              [fmtInt(current?.num_samples), "samples"],
              [versions.length, versions.length === 1 ? "version" : "versions"],
              `${SOURCE_LABEL[kind]} · ${sourceDetail(d.source)}`,
              ...(collection
                ? [
                    <Link key="c" className="link" to={`/collections/${collection.slug}`}>
                      Collection · {collection.name}
                    </Link>,
                  ]
                : []),
              ...(parent
                ? [
                    <Link key="p" className="link" to={`/datasets/${parent.slug}`}>
                      Inside · {parent.name}
                    </Link>,
                  ]
                : []),
              ...(children.length ? [`${children.length} nested ${children.length === 1 ? "dataset" : "datasets"}`] : []),
            ]}
          />
        }
        description={d.description || undefined}
        actions={
          <>
            {current?.status === "ready" && (
              <a href={exportUrl(d.slug, current.version)} className={buttonClass("secondary")} download>
                <Download className="h-4 w-4" /> Export JSONL
              </a>
            )}
            <Button variant="secondary" onClick={derive} loading={deriving} disabled={!current || current.status !== "ready"}>
              <Shuffle className="h-4 w-4" /> Create sample
            </Button>
            <Link to={`/datasets/import?into=${d.slug}`} className={buttonClass("secondary")}>
              <Upload className="h-4 w-4" /> New version
            </Link>
            <Link to={`/experiments/new?dataset=${d.slug}`} className={buttonClass("primary")}>
              <FlaskConical className="h-4 w-4" /> Run benchmark
            </Link>
          </>
        }
      />
      {deriveError && <p className="-mt-4 mb-4 text-sm text-rose-700">{deriveError}</p>}

      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="space-y-5">
          {d.collection_id && (
            <Tabs<Tab>
              tabs={[
                { value: "samples", label: "Samples" },
                { value: "files", label: "Files" },
                { value: "assets", label: "Asset map" },
              ]}
              value={tab}
              onChange={setTab}
            />
          )}
          {tab === "files" && <FilesTab slug={d.slug} root={d.collection_path} />}
          {tab === "assets" && current && <AssetMapTab key={current.version} slug={d.slug} version={current.version} initialStatus={params.get("status") ?? undefined} />}
          <div className={tab === "samples" ? "overflow-hidden rounded-lg border border-line bg-white" : "hidden"}>
            <div className="flex items-center justify-between border-b border-line px-5 py-4">
              <div>
                <h2 className="text-base font-semibold tracking-tight">Samples</h2>
                <p className="mt-0.5 text-xs text-stone-500">
                  Canonical records of v{current?.version} · {current && Object.entries(current.splits).map(([k, n]) => `${k} ${fmtInt(n)}`).join(" · ")}
                </p>
              </div>
              {versions.length > 1 && (
                <SelectControl
                  label="Version"
                  value={String(current?.version ?? "")}
                  onChange={(v) => setParams((p) => ({ ...Object.fromEntries(p), v }), { replace: true })}
                  options={versions.map((v) => ({ value: String(v.version), label: `v${v.version}${v.status !== "ready" ? ` (${v.status})` : ""}` }))}
                />
              )}
            </div>
            <TableToolbar q={q} onQ={setQ} placeholder="Search question, text, reference or ID" shortcut>
              {current && Object.keys(current.splits).length > 1 && (
                <SelectControl
                  label="Split"
                  value={split}
                  onChange={setSplit}
                  options={[{ value: "", label: "All splits" }, ...Object.keys(current.splits).map((s) => ({ value: s, label: s }))]}
                />
              )}
              {current && Object.keys(current.subsets).length > 0 && (
                <SelectControl
                  label="Subset"
                  className="max-w-[14rem]"
                  value={subset}
                  onChange={setSubset}
                  options={[
                    { value: "", label: "All subsets" },
                    ...Object.keys(current.subsets)
                      .sort()
                      .map((s) => ({ value: s, label: humanize(s) })),
                  ]}
                />
              )}
            </TableToolbar>
            {current?.status !== "ready" ? (
              <div className="p-8 text-center text-sm text-stone-500">This version is {current?.status}.</div>
            ) : samples.isLoading ? (
              <Spinner />
            ) : samples.error ? (
              <ErrorState error={samples.error} />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="table-base">
                    <thead>
                      <tr>
                        <th className="rownum">#</th>
                        <th>ID</th>
                        <th>Split</th>
                        {hasSubsets && <th>Subset</th>}
                        <th>Input</th>
                        <th>Reference</th>
                        <th className="text-right">Assets</th>
                        <th>Source</th>
                      </tr>
                    </thead>
                    <tbody>
                      {samples.data!.items.map((s, i) => {
                        const isOpen = openRow === s.id;
                        return (
                          <Fragment key={s.id}>
                            <tr className="cursor-pointer" onClick={() => setOpenRow(isOpen ? null : s.id)}>
                              <td className="rownum">{offset + i + 1}</td>
                              <td className="max-w-[10rem] truncate font-mono text-xs text-stone-800" title={s.external_id}>
                                {s.external_id}
                              </td>
                              <td className="font-mono text-xs text-stone-600">{s.split}</td>
                              {hasSubsets && <td className="max-w-[8rem] truncate text-xs text-stone-600">{s.subset ?? "—"}</td>}
                              <td className="max-w-[18rem] truncate font-mono text-xs text-stone-700" title={cell(s.input)}>
                                {cell(s.input)}
                              </td>
                              <td className="max-w-[12rem] truncate font-mono text-xs text-stone-700" title={cell(s.reference)}>
                                {cell(s.reference)}
                              </td>
                              <td className="text-right font-mono text-xs tabular-nums text-stone-600">{s.assets?.length ?? 0}</td>
                              <td className="max-w-[9rem] truncate font-mono text-xs text-stone-500" title={s.source_file ? `${s.source_file}:${s.source_line ?? ""}` : ""}>
                                {s.source_file ? `${s.source_file.split("/").pop()}:${s.source_line}` : "—"}
                              </td>
                            </tr>
                            {isOpen && (
                              <tr className="hover:bg-transparent">
                                <td className="rownum" />
                                <td colSpan={hasSubsets ? 7 : 6} className="whitespace-normal bg-[#faf9f6] text-sm">
                                  <SampleBody input={s.input} reference={s.reference} assets={s.assets} />
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        );
                      })}
                      {!samples.data!.items.length && (
                        <tr>
                          <td colSpan={8} className="py-12 text-center text-sm text-stone-500">
                            No samples match.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
                <Pagination total={samples.data!.total} limit={limit} offset={offset} onChange={setOffset} />
              </>
            )}
          </div>

          <div className={tab === "samples" ? "overflow-hidden rounded-lg border border-line bg-white" : "hidden"}>
            <div className="border-b border-line px-5 py-4">
              <h2 className="text-base font-semibold tracking-tight">Versions</h2>
              <p className="mt-0.5 text-xs text-stone-500">Versions are immutable; identical content is never stored twice.</p>
            </div>
            <TableToolbar q={versionQ} onQ={setVersionQ} placeholder="Search versions by number, checksum or revision" />
            <div className="overflow-x-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th>Version</th>
                    <th>Status</th>
                    <th className="text-right">Samples</th>
                    <th>Origin</th>
                    <th>Checksum</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {versions
                    .filter((v) => matchesQuery(versionQ, `v${v.version}`, v.checksum, v.source_revision, v.status))
                    .map((v) => {
                      const s = (v.import_options as any)?.sampling;
                      return (
                        <tr key={v.id} className="cursor-pointer" onClick={() => setParams((p) => ({ ...Object.fromEntries(p), v: String(v.version) }), { replace: true })}>
                          <td className="font-medium">
                            v{v.version}
                            {v.version === current?.version && <span className="ml-2 text-xs text-brand-700">viewing</span>}
                          </td>
                          <td>
                            <StatusBadge status={v.status} />
                          </td>
                          <td className="text-right tabular-nums">{fmtInt(v.num_samples)}</td>
                          <td className="text-xs text-stone-600">
                            {v.parent_version_id ? (
                              <span className="inline-flex items-center gap-1">
                                <GitBranch className="h-3 w-3" /> sample
                              </span>
                            ) : s?.enabled ? (
                              `${s.method} sample`
                            ) : (
                              "full import"
                            )}
                          </td>
                          <td className="font-mono text-xs" title={v.checksum ?? ""}>
                            {v.checksum?.slice(0, 12) ?? "—"}
                          </td>
                          <td className="text-xs text-stone-500">{fmtDateTime(v.created_at)}</td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <aside className="space-y-5">{current && <Provenance v={current} />}</aside>
      </div>
    </>
  );
}
