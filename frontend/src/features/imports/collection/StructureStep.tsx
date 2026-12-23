import clsx from "clsx";
import { AlertTriangle, FileJson, Folder, FolderTree } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { inputClass } from "@/components/ui/Field";
import { Notice } from "@/components/ui/Notice";
import { Pagination } from "@/components/ui/Pagination";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { usePaged } from "@/hooks/usePaged";
import type { CollectionInspection, CollectionPlan } from "@/lib/api/types";
import { fmtBytes, fmtInt, matchesQuery } from "@/lib/format";

import { moveFile, NEW_DATASET, relTo, updateDataset } from "./plan";

const SPLITS = ["train", "validation", "val", "dev", "test"];
const ROLE_LABEL: Record<string, string> = {
  data: "Dataset files",
  asset: "Assets",
  metadata: "Metadata",
  data_unsupported: "Other data (not imported)",
  ignored: "Ignored (system files)",
};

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

/** Step 1: review what was detected in the ZIP — which JSONL files form which dataset, and their splits. */
export function StructureStep({ plan, onPlan, inspection }: { plan: CollectionPlan; onPlan: (p: CollectionPlan) => void; inspection: CollectionInspection }) {
  const t = inspection.totals;
  const [q, setQ] = useState("");
  const rowsOf = (path: string) => {
    for (const c of Object.values(inspection.checks)) if (c.files[path] !== undefined) return c.files[path];
    return inspection.data_files?.find((f) => f.name === path)?.rows ?? null;
  };
  const folders = usePaged(
    inspection.folders.filter((f) => matchesQuery(q, f.dir, ROLE_LABEL[f.role] ?? f.role)),
    25,
    q,
  );
  const kept = plan.datasets.filter((d) => d.include).length;

  return (
    <div className="space-y-5">
      <StatStrip
        items={[
          ["Datasets", `${kept} of ${plan.datasets.length}`],
          ["JSONL files", fmtInt(t.jsonl_files)],
          ["Assets", fmtInt(t.assets)],
          ["Referenced", fmtInt(t.referenced), "text-emerald-700"],
          ["Unreferenced", fmtInt(t.unreferenced_assets), t.unreferenced_assets ? "text-amber-700" : undefined],
          ["Archive", fmtBytes(inspection.archive.size)],
        ]}
      />

      {inspection.flags.map((f) => (
        <Notice key={f} icon={<AlertTriangle className="h-4 w-4" />} label="Check">
          {f}
        </Notice>
      ))}

      <div className="rounded-lg border border-line bg-white px-5 py-4">
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-stone-800">Collection name</span>
            <input className={`${inputClass} w-full`} value={plan.name} onChange={(e) => onPlan({ ...plan, name: e.target.value })} />
            <span className="mt-1 block text-xs text-stone-500">The archive becomes one collection; each dataset below is a child you can benchmark on its own.</span>
          </label>
          <div className="text-sm">
            <span className="mb-1.5 block font-medium text-stone-800">Archive</span>
            <div className="font-mono text-xs text-stone-700">{inspection.archive.name}</div>
            <div className="mt-1 text-xs text-stone-500">
              {fmtInt(t.files)} files · {fmtBytes(t.bytes)}
              {inspection.wrapper ? ` · wrapped in ${inspection.wrapper}/` : ""} · every file is kept, including unused assets
            </div>
          </div>
        </div>
      </div>

      {plan.datasets.map((d) => {
        const det = inspection.detected[d.key];
        const rows = d.files.filter((f) => f.include).reduce((n, f) => n + (rowsOf(f.path) ?? 0), 0);
        return (
          <div key={d.key} className={clsx("overflow-hidden rounded-lg border border-line bg-white", !d.include && "opacity-70")}>
            <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-4">
              <input
                type="checkbox"
                className="h-4 w-4"
                checked={d.include}
                aria-label={`Import ${d.name}`}
                onChange={(e) => onPlan(updateDataset(plan, d.key, { include: e.target.checked }))}
              />
              <FolderTree className="h-4 w-4 text-stone-400" />
              <input
                className="h-8 min-w-[12rem] flex-1 rounded-md border border-transparent px-2 text-base font-semibold tracking-tight text-stone-900 hover:border-stone-300 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
                value={d.name}
                aria-label="Dataset name"
                onChange={(e) => onPlan(updateDataset(plan, d.key, { name: e.target.value }))}
              />
              <span className="font-mono text-xs text-stone-500" title="Dataset root inside the archive">
                {d.root || "(archive root)"}/
              </span>
              <Badge>{fmtInt(rows)} rows</Badge>
              {d.asset_fields.length > 0 && (
                <Badge tone="brand" title="Fields that reference files">
                  assets: {d.asset_fields.join(", ")}
                </Badge>
              )}
              {det?.shared_root && <Badge tone="amber">shared folder</Badge>}
            </div>
            <div className="overflow-x-auto">
              <table className="table-base table-grid">
                <thead>
                  <tr>
                    <th className="rownum">#</th>
                    <th className="w-10" />
                    <th>File</th>
                    <th className="text-right">Rows</th>
                    <th>Split</th>
                    <th>Subset</th>
                    <th>Dataset</th>
                  </tr>
                </thead>
                <tbody>
                  {d.files.map((f, fi) => {
                    const setFile = (patch: Partial<typeof f>) =>
                      onPlan(updateDataset(plan, d.key, { files: d.files.map((x) => (x.path === f.path ? { ...x, ...patch } : x)) }));
                    return (
                      <tr key={f.path} className={clsx(!f.include && "text-stone-400")}>
                        <td className="rownum">{fi + 1}</td>
                        <td>
                          <input type="checkbox" className="h-4 w-4" checked={f.include} aria-label={`Include ${f.path}`} onChange={(e) => setFile({ include: e.target.checked })} />
                        </td>
                        <td>
                          <div className="flex items-center gap-2">
                            <FileJson className="h-4 w-4 shrink-0 text-emerald-700" />
                            <span className="font-mono text-xs" title={f.path}>
                              {relTo(f.path, d.root)}
                            </span>
                          </div>
                        </td>
                        <td className="text-right tabular-nums">{fmtInt(rowsOf(f.path))}</td>
                        <td>
                          <input
                            className={`${inputClass} h-8 w-32`}
                            list="collection-splits"
                            value={f.split}
                            onChange={(e) => setFile({ split: e.target.value.trim() || "test" })}
                            aria-label="Split"
                          />
                        </td>
                        <td>
                          <input
                            className={`${inputClass} h-8 w-36`}
                            placeholder="—"
                            value={f.subset ?? ""}
                            onChange={(e) => setFile({ subset: e.target.value || null })}
                            aria-label="Subset"
                          />
                        </td>
                        <td>
                          <select className={`${inputClass} h-8 w-44`} value={d.key} onChange={(e) => onPlan(moveFile(plan, f.path, e.target.value))} aria-label="Move to dataset">
                            {plan.datasets.map((o) => (
                              <option key={o.key} value={o.key}>
                                {o.name}
                              </option>
                            ))}
                            <option value={NEW_DATASET}>New dataset…</option>
                          </select>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {det && det.asset_dirs.length > 0 && (
              <div className="border-t border-line px-5 py-2.5 text-xs text-stone-500">
                Assets found in <span className="font-mono text-stone-700">{det.asset_dirs.slice(0, 4).join(", ")}</span>
                {det.asset_dirs.length > 4 && ` +${det.asset_dirs.length - 4} more`}
              </div>
            )}
          </div>
        );
      })}
      <datalist id="collection-splits">
        {SPLITS.map((s) => (
          <option key={s} value={s} />
        ))}
      </datalist>

      <div className="overflow-hidden rounded-lg border border-line bg-white">
        <div className="border-b border-line px-5 py-4">
          <h2 className="text-base font-semibold tracking-tight">Folders in the archive</h2>
          <p className="mt-0.5 text-xs text-stone-500">Every file is uploaded once by content and stays linked to its dataset with its original path.</p>
        </div>
        <TableToolbar q={q} onQ={setQ} placeholder="Search folders" />
        <div className="overflow-x-auto">
          <table className="table-base table-grid">
            <thead>
              <tr>
                <th className="rownum">#</th>
                <th>Folder</th>
                <th>Contents</th>
                <th className="text-right">Files</th>
                <th className="text-right">Referenced</th>
                <th className="text-right">Size</th>
              </tr>
            </thead>
            <tbody>
              {folders.visible.map((f, i) => (
                <tr key={`${f.dir}:${f.role}`}>
                  <td className="rownum">{folders.offset + i + 1}</td>
                  <td>
                    <span className="flex items-center gap-2 font-mono text-xs">
                      <Folder className="h-4 w-4 text-brand-600" />
                      {f.dir || "(root)"}/
                    </span>
                  </td>
                  <td className="text-xs text-stone-600">{ROLE_LABEL[f.role] ?? f.role}</td>
                  <td className="text-right tabular-nums">{fmtInt(f.files)}</td>
                  <td className="text-right tabular-nums">{f.role === "asset" ? fmtInt(f.referenced) : "—"}</td>
                  <td className="text-right tabular-nums text-stone-600">{fmtBytes(f.bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pagination total={folders.total} limit={folders.limit} offset={folders.offset} onChange={folders.setOffset} />
      </div>
    </div>
  );
}
