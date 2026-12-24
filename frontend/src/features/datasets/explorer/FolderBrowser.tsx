import clsx from "clsx";
import { ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";

import { FileIcon } from "@/components/ui/FileIcon";
import { Pagination } from "@/components/ui/Pagination";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { Tabs } from "@/components/ui/Tabs";
import { fmtBytes, fmtInt } from "@/lib/format";

export interface BrowserFolder {
  path: string;
  name: string;
  files: number;
  bytes: number;
  /** e.g. a "Dataset" badge when the folder is a dataset's folder */
  tag?: ReactNode;
}

export interface BrowserFile {
  path: string;
  name: string;
  kind: string | null;
  role: string;
  size: number;
  ref_count: number;
  /** extra cell, e.g. the split a JSONL file becomes */
  detail?: ReactNode;
  href?: string;
}

const ROLE: Record<string, string> = {
  data: "JSONL",
  asset: "Asset",
  metadata: "Metadata",
  data_unsupported: "Other data",
};

/** The original folder hierarchy as a table: breadcrumbs, sub-folders as rows (click to open),
 * then the folder's files, paged on the server. Search looks through every folder. */
export function FolderBrowser({
  root,
  dir,
  onDir,
  q,
  onQ,
  folders,
  files,
  total,
  limit,
  offset,
  onOffset,
  detailLabel,
  loading,
}: {
  root: string;
  dir: string;
  onDir: (dir: string) => void;
  q: string;
  onQ: (q: string) => void;
  folders: BrowserFolder[];
  files: BrowserFile[];
  total: number;
  limit: number;
  offset: number;
  onOffset: (n: number) => void;
  detailLabel?: string;
  loading?: boolean;
}) {
  const rel =
    root && dir.startsWith(root)
      ? dir.slice(root.length).replace(/^\//, "")
      : dir;
  const crumbs = rel ? rel.split("/") : [];
  const [view, setView] = useState<"table" | "grid">("table");
  const showFolders = !q && offset === 0;
  const start = showFolders ? folders.length : 0;
  const empty = !files.length && !(showFolders && folders.length);
  return (
    <>
      <TableToolbar
        q={q}
        onQ={onQ}
        placeholder="Search file paths in every folder"
      >
        <Tabs<"table" | "grid">
          tabs={[
            { value: "table", label: "Table" },
            { value: "grid", label: "Grid" },
          ]}
          value={view}
          onChange={setView}
        />
      </TableToolbar>
      {!q && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-line bg-subtle px-5 py-2.5">
          <button
            type="button"
            className={clsx(
              "font-mono text-xs",
              crumbs.length
                ? "text-brand-700 hover:underline"
                : "font-semibold text-stone-900",
            )}
            onClick={() => onDir(root)}
          >
            {root || "(archive)"}/
          </button>
          {crumbs.map((c, i) => (
            <span key={i} className="flex items-center gap-1.5">
              <ChevronRight className="h-3 w-3 text-stone-400" />
              <button
                type="button"
                className={clsx(
                  "font-mono text-xs",
                  i === crumbs.length - 1
                    ? "font-semibold text-stone-900"
                    : "text-brand-700 hover:underline",
                )}
                onClick={() =>
                  onDir(
                    [root, ...crumbs.slice(0, i + 1)].filter(Boolean).join("/"),
                  )
                }
              >
                {c}
              </button>
            </span>
          ))}
        </div>
      )}
      {view === "grid" ? (
        <div
          className={clsx(
            "grid grid-cols-2 gap-3 p-4 sm:grid-cols-4 lg:grid-cols-6",
            loading && "opacity-60",
          )}
        >
          {showFolders &&
            folders.map((f) => (
              <button
                key={f.path}
                type="button"
                onClick={() => onDir(f.path)}
                className="flex flex-col items-center gap-2 rounded-md border border-line bg-white px-3 py-4 text-center transition-colors hover:border-stone-300 hover:bg-subtle"
              >
                <FileIcon folder size="lg" />
                <span className="w-full truncate font-mono text-xs font-medium text-stone-900">
                  {f.name}/
                </span>
                <span className="text-xs text-stone-500">
                  {fmtInt(f.files)} {f.files === 1 ? "file" : "files"}
                </span>
                {f.tag}
              </button>
            ))}
          {files.map((f) => {
            const card = (
              <>
                <FileIcon name={f.name} kind={f.kind} size="lg" />
                <span className="w-full truncate font-mono text-xs text-stone-800">
                  {q ? f.path : f.name}
                </span>
                <span className="text-xs text-stone-500">
                  {fmtBytes(f.size)}
                  {f.role === "asset" &&
                    (f.ref_count > 0 ? (
                      <span className="text-emerald-700">
                        {" "}
                        · {fmtInt(f.ref_count)}×
                      </span>
                    ) : (
                      " · unused"
                    ))}
                </span>
              </>
            );
            const cls =
              "flex flex-col items-center gap-2 rounded-md border border-line bg-white px-3 py-4 text-center transition-colors hover:border-stone-300 hover:bg-subtle";
            return f.href ? (
              <a
                key={f.path}
                href={f.href}
                target="_blank"
                rel="noreferrer"
                title={f.path}
                className={cls}
              >
                {card}
              </a>
            ) : (
              <div key={f.path} title={f.path} className={cls}>
                {card}
              </div>
            );
          })}
          {empty && (
            <div className="col-span-full py-12 text-center text-sm text-stone-500">
              {q ? "No files match." : "This folder is empty."}
            </div>
          )}
        </div>
      ) : (
        <div className={clsx("overflow-x-auto", loading && "opacity-60")}>
          <table className="table-base">
            <thead>
              <tr>
                <th className="rownum">#</th>
                <th>Name</th>
                <th>Type</th>
                {detailLabel && <th>{detailLabel}</th>}
                <th className="text-right">Size</th>
                <th className="text-right">Used</th>
                <th className="w-16" />
              </tr>
            </thead>
            <tbody>
              {showFolders &&
                folders.map((f, i) => (
                  <tr
                    key={f.path}
                    className="cursor-pointer"
                    onClick={() => onDir(f.path)}
                  >
                    <td className="rownum">{i + 1}</td>
                    <td>
                      <span className="flex items-center gap-2">
                        <FileIcon folder />
                        <span className="font-mono text-xs font-medium text-brand-700">
                          {f.name}/
                        </span>
                        {f.tag}
                      </span>
                    </td>
                    <td className="text-xs text-stone-500">
                      Folder · {fmtInt(f.files)}{" "}
                      {f.files === 1 ? "file" : "files"}
                    </td>
                    {detailLabel && <td />}
                    <td className="text-right tabular-nums text-stone-600">
                      {fmtBytes(f.bytes)}
                    </td>
                    <td />
                    <td />
                  </tr>
                ))}
              {files.map((f, i) => (
                <tr key={f.path}>
                  <td className="rownum">{start + offset + i + 1}</td>
                  <td>
                    <span className="flex items-center gap-2" title={f.path}>
                      <FileIcon name={f.name} kind={f.kind} />
                      <span className="max-w-[26rem] truncate font-mono text-xs">
                        {q ? f.path : f.name}
                      </span>
                    </span>
                  </td>
                  <td className="text-xs text-stone-600">
                    {ROLE[f.role] ?? f.role}
                  </td>
                  {detailLabel && (
                    <td className="text-xs">
                      {f.detail ?? <span className="text-stone-400">—</span>}
                    </td>
                  )}
                  <td className="text-right tabular-nums text-stone-600">
                    {fmtBytes(f.size)}
                  </td>
                  <td className="text-right tabular-nums">
                    {f.role === "asset" ? (
                      f.ref_count > 0 ? (
                        <span className="text-emerald-700">
                          {fmtInt(f.ref_count)}×
                        </span>
                      ) : (
                        <span className="text-stone-400">unused</span>
                      )
                    ) : (
                      ""
                    )}
                  </td>
                  <td className="text-right">
                    {f.href && (
                      <a
                        href={f.href}
                        target="_blank"
                        rel="noreferrer"
                        className="link text-xs"
                      >
                        Open
                      </a>
                    )}
                  </td>
                </tr>
              ))}
              {empty && (
                <tr>
                  <td
                    colSpan={detailLabel ? 7 : 6}
                    className="py-8 text-center text-sm text-stone-500"
                  >
                    {q ? "No files match." : "This folder is empty."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      <Pagination
        total={total}
        limit={limit}
        offset={offset}
        onChange={onOffset}
      />
    </>
  );
}
