import clsx from "clsx";
import { ChevronRight, FileJson, FileText, Folder } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Pagination } from "@/components/ui/Pagination";
import { ErrorState, Spinner } from "@/components/ui/States";
import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";
import { Tabs } from "@/components/ui/Tabs";
import { Thumb } from "@/components/ui/Thumb";
import { useDatasetFiles } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { assetThumbUrl, assetUrl } from "@/lib/api/endpoints";
import type { DatasetFileRow } from "@/lib/api/types";
import { fmtBytes, fmtInt } from "@/lib/format";

const ROLE_LABEL: Record<string, string> = { asset: "Asset", data: "Dataset file", metadata: "Metadata", data_unsupported: "Other data", ignored: "Ignored" };

const thumbOf = (f: DatasetFileRow, w: number) => (f.asset_id && f.kind === "image" ? assetThumbUrl(f.asset_id, w) : null);
const iconFor = (f: DatasetFileRow) => (f.role === "data" ? FileJson : FileText);

function UseBadge({ f }: { f: DatasetFileRow }) {
  if (f.role !== "asset") return <span className="text-xs text-stone-500">{ROLE_LABEL[f.role] ?? f.role}</span>;
  return f.ref_count ? <Badge tone="green">used {fmtInt(f.ref_count)}×</Badge> : <Badge tone="amber">unreferenced</Badge>;
}

/** Browse every file the archive held for this dataset, by folder, with thumbnails. */
export function FilesTab({ slug, root }: { slug: string; root: string | null | undefined }) {
  const [dir, setDir] = useState("");
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [used, setUsed] = useState("");
  const [view, setView] = useState<"grid" | "list">("grid");
  const [offset, setOffset] = useState(0);
  const query = useDebounced(q);
  const limit = view === "grid" ? 48 : 50;
  useEffect(() => setOffset(0), [dir, query, role, used, view]);
  const files = useDatasetFiles(slug, {
    dir,
    q: query || undefined,
    role: role || undefined,
    referenced: used === "" ? undefined : used === "yes",
    limit,
    offset,
  });
  const page = files.data;
  const crumbs = dir ? dir.split("/") : [];

  return (
    <div className="overflow-hidden rounded-lg border border-line bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0">
          <h2 className="text-base font-semibold tracking-tight">Files</h2>
          <p className="mt-0.5 text-xs text-stone-500">
            {page ? `${fmtInt(page.totals.files)} files · ${fmtBytes(page.totals.bytes)} · ${fmtInt(page.totals.referenced)} referenced by records` : "Everything from the archive, stored once by content"}
          </p>
        </div>
        <Tabs<"grid" | "list">
          tabs={[
            { value: "grid", label: "Grid" },
            { value: "list", label: "List" },
          ]}
          value={view}
          onChange={setView}
        />
      </div>
      <TableToolbar q={q} onQ={setQ} placeholder="Search file paths in every folder">
        <SelectControl
          label="Type"
          value={role}
          onChange={setRole}
          options={[{ value: "", label: "All files" }, ...Object.entries(ROLE_LABEL).map(([value, label]) => ({ value, label }))]}
        />
        <SelectControl
          label="Usage"
          value={used}
          onChange={setUsed}
          options={[
            { value: "", label: "Used or not" },
            { value: "yes", label: "Referenced" },
            { value: "no", label: "Unreferenced" },
          ]}
        />
      </TableToolbar>

      <nav className="flex flex-wrap items-center gap-1 border-b border-line bg-[#faf9f6] px-5 py-2.5 text-sm" aria-label="Folder">
        <button className={clsx("font-mono text-xs", dir ? "text-brand-700 hover:underline" : "font-semibold text-stone-900")} onClick={() => setDir("")}>
          {root || "root"}/
        </button>
        {crumbs.map((c, i) => (
          <span key={i} className="flex items-center gap-1">
            <ChevronRight className="h-3.5 w-3.5 text-stone-400" />
            <button
              className={clsx("font-mono text-xs", i === crumbs.length - 1 ? "font-semibold text-stone-900" : "text-brand-700 hover:underline")}
              onClick={() => setDir(crumbs.slice(0, i + 1).join("/"))}
            >
              {c}
            </button>
          </span>
        ))}
        {query && <span className="ml-2 text-xs text-stone-500">· searching all folders</span>}
      </nav>

      {files.isLoading ? (
        <Spinner />
      ) : files.error ? (
        <ErrorState error={files.error} />
      ) : (
        <>
          {!query && page!.folders.length > 0 && (
            <div className="grid gap-2 border-b border-line p-4 sm:grid-cols-2 lg:grid-cols-4">
              {page!.folders.map((f) => (
                <button
                  key={f.dir}
                  onClick={() => setDir(f.dir)}
                  className="flex items-center gap-3 rounded-md border border-line px-3 py-2.5 text-left transition-colors hover:border-stone-300 hover:bg-[#faf9f6]"
                >
                  <Folder className="h-5 w-5 shrink-0 text-brand-600" />
                  <span className="min-w-0">
                    <span className="block truncate font-mono text-xs font-medium text-stone-900">{f.name}/</span>
                    <span className="block text-xs text-stone-500">
                      {fmtInt(f.files)} files · {fmtInt(f.referenced)} used · {fmtBytes(f.bytes)}
                    </span>
                  </span>
                </button>
              ))}
            </div>
          )}

          {!page!.items.length ? null : view === "grid" ? (
            <div className="grid grid-cols-2 gap-3 p-4 sm:grid-cols-4 lg:grid-cols-6">
              {page!.items.map((f) => {
                const Icon = iconFor(f);
                return (
                  <a
                    key={f.id}
                    href={f.asset_id ? assetUrl(f.asset_id) : undefined}
                    target="_blank"
                    rel="noreferrer"
                    className="group overflow-hidden rounded-md border border-line bg-white transition-shadow hover:shadow-[0_2px_8px_rgba(28,25,23,0.08)]"
                    title={f.path}
                  >
                    <div className="flex aspect-square items-center justify-center bg-[#f6f5f1]">
                      {thumbOf(f, 320) ? (
                        <img src={thumbOf(f, 320)!} alt={f.name} loading="lazy" className="h-full w-full object-cover" />
                      ) : (
                        <Icon className="h-8 w-8 text-stone-400" />
                      )}
                    </div>
                    <div className="space-y-1 px-2.5 py-2">
                      <div className="truncate font-mono text-xs text-stone-800">{f.name}</div>
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-xs text-stone-500">{fmtBytes(f.size)}</span>
                        <UseBadge f={f} />
                      </div>
                    </div>
                  </a>
                );
              })}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th>File</th>
                    <th>Type</th>
                    <th>Usage</th>
                    <th className="text-right">Size</th>
                    <th>SHA-256</th>
                  </tr>
                </thead>
                <tbody>
                  {page!.items.map((f) => (
                    <tr key={f.id}>
                      <td>
                        <div className="flex items-center gap-3">
                          <Thumb src={thumbOf(f, 160)} kind={f.kind} alt={f.name} size={40} href={f.asset_id ? assetUrl(f.asset_id) : undefined} />
                          <span className="max-w-[28rem] truncate font-mono text-xs text-stone-800" title={f.path}>
                            {query ? f.rel_path : f.name}
                          </span>
                        </div>
                      </td>
                      <td className="text-xs text-stone-600">{f.mime ?? f.kind ?? "—"}</td>
                      <td>
                        <UseBadge f={f} />
                      </td>
                      <td className="text-right tabular-nums text-stone-600">{fmtBytes(f.size)}</td>
                      <td className="font-mono text-xs text-stone-500" title={f.sha256 ?? ""}>
                        {f.sha256?.slice(0, 12) ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!page!.items.length && !page!.folders.length && <div className="px-5 py-12 text-center text-sm text-stone-500">No files here.</div>}
          <Pagination total={page!.total} limit={limit} offset={offset} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
