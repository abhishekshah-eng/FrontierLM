import clsx from "clsx";
import { ChevronRight, ExternalLink } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { FileIcon } from "@/components/ui/FileIcon";
import { Pagination } from "@/components/ui/Pagination";
import { ErrorState, Spinner } from "@/components/ui/States";
import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";
import { Tabs } from "@/components/ui/Tabs";
import { useDatasetFiles } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { assetUrl } from "@/lib/api/endpoints";
import type { DatasetFileRow } from "@/lib/api/types";
import { fmtBytes, fmtInt } from "@/lib/format";

const ROLE_LABEL: Record<string, string> = { asset: "Asset", data: "Dataset file", metadata: "Metadata", data_unsupported: "Other data", ignored: "Ignored" };
const PAGE = 100;

function Usage({ f }: { f: DatasetFileRow }) {
  if (f.role !== "asset") return <span className="text-xs text-stone-500">—</span>;
  return f.ref_count ? <Badge tone="green">{fmtInt(f.ref_count)}×</Badge> : <Badge tone="amber">unused</Badge>;
}

/** Browse every file the archive held for this dataset, folder by folder, like a bucket browser. */
export function FilesTab({ slug, root }: { slug: string; root: string | null | undefined }) {
  const [dir, setDir] = useState("");
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [used, setUsed] = useState("");
  const [view, setView] = useState<"table" | "grid">("table");
  const [offset, setOffset] = useState(0);
  const query = useDebounced(q);
  useEffect(() => setOffset(0), [dir, query, role, used]);
  const files = useDatasetFiles(slug, {
    dir,
    q: query || undefined,
    role: role || undefined,
    referenced: used === "" ? undefined : used === "yes",
    limit: PAGE,
    offset,
  });
  const first = files.data;
  const items = first?.items ?? [];
  const folders = query || offset ? [] : (first?.folders ?? []);
  const total = first?.total ?? 0;
  const crumbs = dir ? dir.split("/") : [];
  const open = (f: DatasetFileRow) => (f.asset_id ? assetUrl(f.asset_id) : undefined);

  return (
    <div className="overflow-hidden rounded-lg border border-line bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0">
          <h2 className="text-base font-semibold tracking-tight">Files</h2>
          <p className="mt-0.5 text-xs text-stone-500">
            {first ? `${fmtInt(first.totals.files)} files · ${fmtBytes(first.totals.bytes)} · ${fmtInt(first.totals.referenced)} referenced by records` : "Everything from the archive, stored once by content"}
          </p>
        </div>
        <Tabs<"table" | "grid">
          tabs={[
            { value: "table", label: "Table" },
            { value: "grid", label: "Grid" },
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

      <nav className="flex flex-wrap items-center gap-1 border-b border-line bg-[#faf9f6] px-5 py-2 text-sm" aria-label="Folder">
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
        <div className="max-h-[70vh] overflow-auto">
          {view === "table" ? (
            <table className="table-base table-grid">
              <thead>
                <tr>
                  <th className="rownum">#</th>
                  <th>Name</th>
                  <th>Type</th>
                  <th className="text-right">Size</th>
                  <th className="text-right">Used</th>
                  <th>SHA-256</th>
                  <th className="w-10" />
                </tr>
              </thead>
              <tbody>
                {folders.map((f) => (
                  <tr key={f.dir} className="cursor-pointer" onClick={() => setDir(f.dir)}>
                    <td className="rownum" />
                    <td>
                      <span className="flex items-center gap-2 font-mono text-xs font-medium text-stone-900">
                        <FileIcon folder /> {f.name}/
                      </span>
                    </td>
                    <td className="text-xs text-stone-500">Folder · {fmtInt(f.files)} files</td>
                    <td className="text-right font-mono text-xs tabular-nums text-stone-600">{fmtBytes(f.bytes)}</td>
                    <td className="text-right font-mono text-xs tabular-nums text-stone-600">{fmtInt(f.referenced)}</td>
                    <td />
                    <td>
                      <ChevronRight className="h-4 w-4 text-stone-400" />
                    </td>
                  </tr>
                ))}
                {items.map((f, i) => (
                  <tr key={f.id}>
                    <td className="rownum">{offset + i + 1}</td>
                    <td>
                      <span className="flex items-center gap-2">
                        <FileIcon name={f.name} kind={f.kind} />
                        <span className="max-w-[26rem] truncate font-mono text-xs text-stone-800" title={f.path}>
                          {query ? f.rel_path : f.name}
                        </span>
                      </span>
                    </td>
                    <td className="text-xs text-stone-600">{f.mime ?? ROLE_LABEL[f.role] ?? f.role}</td>
                    <td className="text-right font-mono text-xs tabular-nums text-stone-600">{fmtBytes(f.size)}</td>
                    <td className="text-right">
                      <Usage f={f} />
                    </td>
                    <td className="font-mono text-xs text-stone-500" title={f.sha256 ?? ""}>
                      {f.sha256?.slice(0, 12) ?? "—"}
                    </td>
                    <td>
                      {open(f) && (
                        <a href={open(f)} target="_blank" rel="noreferrer" className="text-stone-400 hover:text-brand-700" title="Open file">
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                      )}
                    </td>
                  </tr>
                ))}
                {!items.length && !folders.length && (
                  <tr>
                    <td colSpan={7} className="py-12 text-center text-sm text-stone-500">
                      No files here.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          ) : (
            <div className="grid grid-cols-2 gap-3 p-4 sm:grid-cols-4 lg:grid-cols-6">
              {folders.map((f) => (
                <button
                  key={f.dir}
                  onClick={() => setDir(f.dir)}
                  className="flex flex-col items-center gap-2 rounded-md border border-line px-3 py-4 text-center transition-colors hover:border-stone-300 hover:bg-[#faf9f6]"
                >
                  <FileIcon folder size="lg" />
                  <span className="w-full truncate font-mono text-xs font-medium text-stone-900">{f.name}/</span>
                  <span className="text-xs text-stone-500">{fmtInt(f.files)} files</span>
                </button>
              ))}
              {items.map((f) => (
                <a
                  key={f.id}
                  href={open(f)}
                  target="_blank"
                  rel="noreferrer"
                  title={f.path}
                  className="flex flex-col items-center gap-2 rounded-md border border-line px-3 py-4 text-center transition-colors hover:border-stone-300 hover:bg-[#faf9f6]"
                >
                  <FileIcon name={f.name} kind={f.kind} size="lg" />
                  <span className="w-full truncate font-mono text-xs text-stone-800">{f.name}</span>
                  <span className="flex items-center gap-1.5 text-xs text-stone-500">
                    {fmtBytes(f.size)} <Usage f={f} />
                  </span>
                </a>
              ))}
              {!items.length && !folders.length && <div className="col-span-full py-12 text-center text-sm text-stone-500">No files here.</div>}
            </div>
          )}
        </div>
        <Pagination total={total} limit={PAGE} offset={offset} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
