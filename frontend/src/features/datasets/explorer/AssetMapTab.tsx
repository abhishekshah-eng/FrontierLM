import { ExternalLink } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { FileIcon } from "@/components/ui/FileIcon";
import { Pagination } from "@/components/ui/Pagination";
import { ErrorState, Spinner } from "@/components/ui/States";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { Tabs } from "@/components/ui/Tabs";
import { useDatasetReferences } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { assetUrl } from "@/lib/api/endpoints";
import type { MatchStatus } from "@/lib/api/types";
import { fmtInt } from "@/lib/format";

import { countProblems, MATCH, STATUS_ORDER } from "../../imports/collection/matchStatus";

/** Every reference the records made, in one row with the stored file it resolved to. */
export function AssetMapTab({ slug, version, initialStatus }: { slug: string; version: number; initialStatus?: string }) {
  const [status, setStatus] = useState(initialStatus ?? "");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const query = useDebounced(q);
  const limit = 100;
  useEffect(() => setOffset(0), [status, query, version]);
  const refs = useDatasetReferences(slug, version, { status: status || undefined, q: query || undefined, limit, offset });
  const items = refs.data?.items ?? [];
  const by = refs.data?.by_status ?? {};
  const total = Object.values(by).reduce((n, v) => n + (v ?? 0), 0);
  const problems = countProblems(by);
  const statuses = STATUS_ORDER.filter((s) => by[s]);

  return (
    <div className="overflow-hidden rounded-lg border border-line bg-white">
      <div className="border-b border-line px-5 py-4">
        <h2 className="text-base font-semibold tracking-tight">Asset map</h2>
        <p className="mt-0.5 text-xs text-stone-500">
          How each reference in v{version} was matched. Records store portable asset:// links; URLs are made when you read or export.
        </p>
      </div>
      <div className="border-b border-line px-5 py-3">
        <Tabs
          tabs={[
            { value: "", label: "All", count: total },
            ...(problems ? [{ value: "problems", label: "Problems", count: problems }] : []),
            ...statuses.map((s) => ({ value: s, label: MATCH[s].label, count: by[s] })),
          ]}
          value={status}
          onChange={setStatus}
        />
      </div>
      <TableToolbar q={q} onQ={setQ} placeholder="Search references or stored paths" />
      {refs.isLoading ? (
        <Spinner />
      ) : refs.error ? (
        <ErrorState error={refs.error} />
      ) : (
        <>
        <div className="max-h-[70vh] overflow-auto">
          <table className="table-base table-grid">
            <thead>
              <tr>
                <th className="rownum">#</th>
                <th>Reference</th>
                <th>Match</th>
                <th>Stored path</th>
                <th>SHA-256</th>
                <th className="text-right">Rows</th>
                <th className="w-10" />
              </tr>
            </thead>
            <tbody>
              {items.map((r, i) => {
                const m = MATCH[r.status as MatchStatus];
                return (
                  <tr key={r.id}>
                    <td className="rownum">{offset + i + 1}</td>
                    <td className="max-w-[14rem] truncate font-mono text-xs text-stone-900" title={`${r.reference}${r.record_dir ? `  (in ${r.record_dir}/)` : ""}`}>
                      {r.reference}
                    </td>
                    <td>
                      <Badge tone={m?.tone ?? "neutral"} title={r.method || m?.hint}>
                        {m?.label ?? r.status}
                      </Badge>
                    </td>
                    <td className="max-w-[16rem] truncate font-mono text-xs" title={r.path ?? r.hint ?? ""}>
                      {r.path ? (
                        <span className="flex min-w-0 items-center gap-2 text-stone-800">
                          <FileIcon name={r.path} />
                          <span className="truncate">{r.path}</span>
                        </span>
                      ) : (
                        <span className="text-stone-500">
                          {r.candidates.length ? `${r.candidates.length} candidate(s): ${r.candidates.slice(0, 2).join(", ")}` : (r.hint ?? "no file matched")}
                        </span>
                      )}
                    </td>
                    <td className="font-mono text-xs text-stone-500">{r.sha256?.slice(0, 12) ?? "—"}</td>
                    <td className="text-right font-mono text-xs tabular-nums">{fmtInt(r.occurrences)}</td>
                    <td>
                      {r.asset_id && (
                        <a href={assetUrl(r.asset_id)} target="_blank" rel="noreferrer" className="text-stone-400 hover:text-brand-700" title="Open file">
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                      )}
                    </td>
                  </tr>
                );
              })}
              {!items.length && (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-sm text-stone-500">
                    {total ? "No references match." : "This version has no asset references."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pagination total={refs.data?.total ?? 0} limit={limit} offset={offset} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
