import clsx from "clsx";
import { AlertTriangle } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { inputClass } from "@/components/ui/Field";
import { Notice } from "@/components/ui/Notice";
import { FolderBrowser } from "@/features/datasets/explorer/FolderBrowser";
import { useArchiveTree } from "@/hooks/queries";
import { archiveFileUrl } from "@/lib/api/endpoints";
import type { CollectionDatasetPlan, CollectionInspection, CollectionPlan } from "@/lib/api/types";
import { fmtBytes, fmtInt } from "@/lib/format";

import { relTo, updateDataset } from "./plan";

export function StatStrip({ items }: { items: [string, React.ReactNode, string?][] }) {
  return (
    <div className="grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-3 lg:grid-cols-6">
      {items.map(([label, v, tone]) => (
        <div key={label} className="bg-white px-5 py-4">
          <div className="text-xs text-stone-500">{label}</div>
          <div className={clsx("mt-1 text-2xl font-semibold tabular-nums", tone ?? "text-stone-900")}>{v}</div>
        </div>
      ))}
    </div>
  );
}

/** Datasets in tree order (parents before children) with their depth. */
export function datasetTree(datasets: CollectionDatasetPlan[]): { d: CollectionDatasetPlan; depth: number }[] {
  const keys = new Set(datasets.map((d) => d.key));
  const children = new Map<string | null, CollectionDatasetPlan[]>();
  for (const d of datasets) {
    const parent = d.parent && keys.has(d.parent) ? d.parent : null;
    children.set(parent, [...(children.get(parent) ?? []), d]);
  }
  const out: { d: CollectionDatasetPlan; depth: number }[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const d of (children.get(parent) ?? []).sort((a, b) => Number(!!b.is_root) - Number(!!a.is_root) || a.root.localeCompare(b.root))) {
      out.push({ d, depth });
      walk(d.key, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

const PAGE = 100;

/** Step 1: the collection as detected: a dataset per folder holding JSONL files (nested under the
 * dataset folder above it), each owning only the JSONL files in its own folder, plus the ZIP's
 * folders as uploaded. */
export function StructureStep({
  plan,
  onPlan,
  inspection,
  importId,
  stamp,
}: {
  plan: CollectionPlan;
  onPlan: (p: CollectionPlan) => void;
  inspection: CollectionInspection;
  importId: string;
  stamp: string;
}) {
  const t = inspection.totals;
  const root = inspection.wrapper ?? "";
  const rowsOf = (path: string) => {
    for (const c of Object.values(inspection.checks)) if (c.files[path] !== undefined) return c.files[path];
    return inspection.data_files?.find((f) => f.name === path)?.rows ?? null;
  };
  const tree = useMemo(() => datasetTree(plan.datasets), [plan.datasets]);
  const byKey = new Map(plan.datasets.map((d) => [d.key, d]));
  const withRecords = plan.datasets.filter((d) => d.include && d.files.some((f) => f.include)).length;

  const [dir, setDir] = useState(root);
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  useEffect(() => setOffset(0), [dir, q]);
  const listing = useArchiveTree(importId, { dir, q: q || undefined, limit: PAGE, offset }, stamp);
  const datasetAt = new Map(plan.datasets.map((d) => [d.root, d]));

  return (
    <div className="space-y-5">
      <StatStrip
        items={[
          ["Datasets", fmtInt(plan.datasets.length)],
          ["With records", fmtInt(withRecords)],
          ["JSONL files", fmtInt(t.jsonl_files)],
          ["Assets", fmtInt(t.assets)],
          ["Unreferenced", fmtInt(t.unreferenced_assets), t.unreferenced_assets ? "text-amber-700" : undefined],
          ["Archive", fmtBytes(inspection.archive.size)],
        ]}
      />

      {inspection.flags.map((f) => (
        <Notice key={f} icon={<AlertTriangle className="h-4 w-4" />} label="Note">
          {f}
        </Notice>
      ))}

      <div className="rounded-lg border border-line bg-white px-5 py-4">
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-stone-800">Collection name</span>
            <input className={`${inputClass} w-full`} value={plan.name} onChange={(e) => onPlan({ ...plan, name: e.target.value })} />
            <span className="mt-1 block text-xs text-stone-500">
              The ZIP becomes one collection. Every folder holding JSONL files is a dataset of its own.
            </span>
          </label>
          <div className="text-sm">
            <span className="mb-1.5 block font-medium text-stone-800">Archive</span>
            <div className="font-mono text-xs text-stone-700">{inspection.archive.name}</div>
            <div className="mt-1 text-xs text-stone-500">
              {fmtInt(t.files)} files · {fmtBytes(t.bytes)} · collection folder <span className="font-mono">{root || "(archive root)"}/</span> · every
              file is kept with its original path, assets are stored once
            </div>
          </div>
        </div>
      </div>

      <Card>
        <CardHeader
          title="Datasets"
          subtitle="One per folder with JSONL files. A dataset owns only the JSONL files in its own folder; datasets in sub-folders are separate."
        />
        <div className="overflow-x-auto">
          <table className="table-base">
            <thead>
              <tr>
                <th className="rownum">#</th>
                <th className="w-10" />
                <th>Dataset</th>
                <th>Parent</th>
                <th>Folder</th>
                <th className="text-right">JSONL files</th>
                <th className="text-right">Records</th>
                <th>Asset fields</th>
              </tr>
            </thead>
            <tbody>
              {tree.map(({ d }, i) => {
                const files = d.files.filter((f) => f.include);
                const rows = files.reduce((n, f) => n + (rowsOf(f.path) ?? 0), 0);
                return (
                  <tr key={d.key} className={clsx(!d.include && !d.is_root && "text-stone-400")}>
                    <td className="rownum">{i + 1}</td>
                    <td>
                      <input
                        type="checkbox"
                        className="h-4 w-4"
                        checked={d.is_root || d.include}
                        disabled={d.is_root}
                        title={d.is_root ? "The collection's top folder is always a dataset" : undefined}
                        aria-label={`Import ${d.name}`}
                        onChange={(e) => onPlan(updateDataset(plan, d.key, { include: e.target.checked }))}
                      />
                    </td>
                    <td>
                      <span className="flex items-center gap-1.5">
                        <input
                          className="h-8 min-w-[10rem] rounded-md border border-transparent px-2 text-sm font-medium text-stone-900 hover:border-stone-300 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
                          value={d.name}
                          aria-label="Dataset name"
                          onChange={(e) => onPlan(updateDataset(plan, d.key, { name: e.target.value }))}
                        />
                        {d.is_root && <Badge tone="brand">Root</Badge>}
                      </span>
                    </td>
                    <td className="text-sm text-stone-600">
                      {d.parent && byKey.get(d.parent) ? byKey.get(d.parent)!.name : <span className="text-stone-400">—</span>}
                    </td>
                    <td>
                      <button type="button" className="font-mono text-xs text-brand-700 hover:underline" onClick={() => setDir(d.root)}>
                        {relTo(d.root, root) === d.root && d.root === root ? "/" : `${relTo(d.root, root)}/`}
                      </button>
                    </td>
                    <td className="text-right tabular-nums">{fmtInt(d.files.length)}</td>
                    <td className="text-right tabular-nums">{d.files.length ? fmtInt(rows) : <span className="text-stone-400">none</span>}</td>
                    <td className="text-xs text-stone-600">{d.asset_fields.join(", ") || "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Card>
        <CardHeader
          title="JSONL files"
          subtitle="Each file is a split named after the file. Untick a file to leave it out; rename its split if you like."
        />
        <div className="overflow-x-auto">
          <table className="table-base">
            <thead>
              <tr>
                <th className="rownum">#</th>
                <th className="w-10" />
                <th>File</th>
                <th>Dataset</th>
                <th>Split</th>
                <th className="text-right">Records</th>
              </tr>
            </thead>
            <tbody>
              {tree
                .flatMap(({ d }) => d.files.map((f) => ({ d, f })))
                .map(({ d, f }, i) => {
                  const setFile = (patch: Partial<typeof f>) =>
                    onPlan(updateDataset(plan, d.key, { files: d.files.map((x) => (x.path === f.path ? { ...x, ...patch } : x)) }));
                  const off = !f.include || !d.include;
                  return (
                    <tr key={f.path} className={clsx(off && "text-stone-400")}>
                      <td className="rownum">{i + 1}</td>
                      <td>
                        <input
                          type="checkbox"
                          className="h-4 w-4"
                          checked={f.include}
                          disabled={!d.include}
                          aria-label={`Include ${f.path}`}
                          onChange={(e) => setFile({ include: e.target.checked })}
                        />
                      </td>
                      <td>
                        <span className="font-mono text-xs" title={f.path}>
                          {f.path.split("/").pop()}
                        </span>
                        <span className="ml-2 font-mono text-[11px] text-stone-400">{relTo(d.root, root) === d.root && d.root === root ? "" : `${relTo(d.root, root)}/`}</span>
                      </td>
                      <td className="text-sm">{byKey.get(d.key)?.name}</td>
                      <td>
                        <input
                          className={`${inputClass} h-8 w-48`}
                          value={f.split}
                          maxLength={180}
                          onChange={(e) => setFile({ split: e.target.value.replace(/[/\\\n\r\t]/g, "") })}
                          onBlur={() => !f.split.trim() && setFile({ split: (f.path.split("/").pop() ?? "data").replace(/\.(jsonl|ndjson)(\.gz)?$/i, "") })}
                          aria-label="Split"
                        />
                      </td>
                      <td className="text-right tabular-nums">{fmtInt(rowsOf(f.path))}</td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
      </Card>

      <Card>
        <CardHeader title="Browse the ZIP" subtitle="The folders exactly as uploaded. Dataset folders are marked; any dataset may use assets from any folder." />
        <FolderBrowser
          root={root}
          dir={dir}
          onDir={(d) => {
            setQ("");
            setDir(d);
          }}
          q={q}
          onQ={setQ}
          loading={listing.isFetching}
          folders={(listing.data?.folders ?? []).map((f) => ({
            path: f.dir,
            name: f.name,
            files: f.files,
            bytes: f.bytes,
            tag: datasetAt.get(f.dir) ? <Badge tone="brand">Dataset · {datasetAt.get(f.dir)!.name}</Badge> : undefined,
          }))}
          files={(listing.data?.items ?? []).map((f) => ({
            path: f.path,
            name: f.name,
            kind: f.kind,
            role: f.role,
            size: f.size,
            ref_count: f.ref_count,
            detail: f.split ? <span className="font-mono">{f.split}</span> : undefined,
            href: archiveFileUrl(importId, f.path),
          }))}
          detailLabel="Split"
          total={listing.data?.total ?? 0}
          limit={PAGE}
          offset={offset}
          onOffset={setOffset}
        />
      </Card>
    </div>
  );
}
