import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { Pagination } from "@/components/ui/Pagination";
import { ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";
import { useImports } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { fmtAgo, fmtInt } from "@/lib/format";

import { SOURCE_LABEL, SourceLogo } from "../datasets/SourceLogo";
import { STAGE_LABEL, importPercent } from "./importStatus";

const STATUSES = ["", "configuring", "queued", "processing", "completed", "failed", "cancelled", "uploading", "inspecting"];

export function ImportHistory() {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const query = useDebounced(q);
  const imports = useImports({ q: query, status, limit, offset });

  return (
    <div className="overflow-hidden rounded-lg border border-line bg-white">
      <TableToolbar
        q={q}
        onQ={(v) => {
          setQ(v);
          setOffset(0);
        }}
        placeholder="Search imports by name or source"
        shortcut
      >
        <SelectControl
          label="Status"
          value={status}
          onChange={(v) => {
            setStatus(v);
            setOffset(0);
          }}
          options={STATUSES.map((s) => ({ value: s, label: s ? (s === "configuring" ? "Needs setup" : s[0].toUpperCase() + s.slice(1)) : "All statuses" }))}
        />
      </TableToolbar>
      {imports.isLoading ? (
        <Spinner />
      ) : imports.error ? (
        <ErrorState error={imports.error} />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Import</th>
                  <th>Status</th>
                  <th className="text-right">Rows</th>
                  <th>Result</th>
                  <th>Started</th>
                </tr>
              </thead>
              <tbody>
                {imports.data!.items.map((i) => {
                  const pct = importPercent(i.status, i.progress, i.total_rows);
                  const kind = i.source_type === "upload" ? "upload" : i.source_type === "url" ? "url" : i.source_type;
                  return (
                    <tr key={i.id} className="cursor-pointer" onClick={() => navigate(`/imports/${i.id}`)}>
                      <td>
                        <div className="flex items-center gap-3">
                          <SourceLogo kind={kind} size="sm" />
                          <div className="min-w-0">
                            <div className="truncate font-medium text-stone-900">{i.name}</div>
                            <div className="text-xs text-stone-500">{SOURCE_LABEL[kind]}</div>
                          </div>
                        </div>
                      </td>
                      <td>
                        <StatusBadge status={i.status} />
                        {i.status === "processing" && (
                          <div className="mt-1 flex items-center gap-2 text-xs text-stone-500">
                            <div className="h-1 w-24 overflow-hidden rounded-full bg-stone-100">
                              <div className="h-full bg-brand-600 transition-all" style={{ width: `${pct ?? 5}%` }} />
                            </div>
                            {STAGE_LABEL[i.progress.stage ?? ""] ?? i.progress.stage}
                          </div>
                        )}
                        {i.status === "failed" && i.error && (
                          <div className="mt-1 max-w-xs truncate text-xs text-rose-700" title={i.error}>
                            {i.error}
                          </div>
                        )}
                      </td>
                      <td className="text-right tabular-nums">
                        {i.rows_written !== null ? fmtInt(i.rows_written) : fmtInt(i.total_rows)}
                        {i.rows_written !== null && i.total_rows !== null && i.rows_written !== i.total_rows && (
                          <div className="text-xs text-stone-500">of {fmtInt(i.total_rows)}</div>
                        )}
                      </td>
                      <td onClick={(e) => e.stopPropagation()}>
                        {i.dataset_slug ? (
                          <Link to={`/datasets/${i.dataset_slug}`} className="link">
                            {i.dataset_slug} v{i.dataset_version}
                          </Link>
                        ) : i.status === "configuring" ? (
                          <Link to={`/imports/${i.id}`} className="link">
                            Continue setup →
                          </Link>
                        ) : (
                          <span className="text-stone-400">—</span>
                        )}
                      </td>
                      <td className="text-xs text-stone-500">{fmtAgo(i.created_at)}</td>
                    </tr>
                  );
                })}
                {!imports.data!.items.length && (
                  <tr>
                    <td colSpan={5} className="py-12 text-center text-sm text-stone-500">
                      {q || status ? "No imports match." : "No imports yet."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <Pagination total={imports.data!.total} limit={limit} offset={offset} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
