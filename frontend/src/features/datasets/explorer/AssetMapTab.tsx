import { ArrowRight } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Pagination } from "@/components/ui/Pagination";
import { ErrorState, Spinner } from "@/components/ui/States";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { Tabs } from "@/components/ui/Tabs";
import { isImagePath, Thumb } from "@/components/ui/Thumb";
import { useDatasetReferences } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { assetThumbUrl, assetUrl } from "@/lib/api/endpoints";
import type { MatchStatus } from "@/lib/api/types";
import { fmtInt } from "@/lib/format";

import { countProblems, MATCH, STATUS_ORDER } from "../../imports/collection/matchStatus";

/** Every reference the records made, side by side with the stored file it resolved to. */
export function AssetMapTab({ slug, version, initialStatus }: { slug: string; version: number; initialStatus?: string }) {
  const [status, setStatus] = useState(initialStatus ?? "");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const query = useDebounced(q);
  const limit = 40;
  useEffect(() => setOffset(0), [status, query, version]);
  const refs = useDatasetReferences(slug, version, { status: status || undefined, q: query || undefined, limit, offset });
  const by = refs.data?.by_status ?? {};
  const total = Object.values(by).reduce((n, v) => n + (v ?? 0), 0);
  const problems = countProblems(by);
  const statuses = STATUS_ORDER.filter((s) => by[s]);

  return (
    <div className="overflow-hidden rounded-lg border border-line bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div>
          <h2 className="text-base font-semibold tracking-tight">Asset map</h2>
          <p className="mt-0.5 text-xs text-stone-500">
            How each reference in v{version} was matched. Records store portable asset:// links; URLs are made when you read or export.
          </p>
        </div>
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
      <TableToolbar q={q} onQ={setQ} placeholder="Search references or stored paths" className="border-t-0" />
      {refs.isLoading ? (
        <Spinner />
      ) : refs.error ? (
        <ErrorState error={refs.error} />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Reference in the record</th>
                  <th className="w-8" />
                  <th>Stored file</th>
                  <th>Match</th>
                  <th className="text-right">Rows</th>
                </tr>
              </thead>
              <tbody>
                {refs.data!.items.map((r) => {
                  const m = MATCH[r.status as MatchStatus];
                  return (
                    <tr key={r.id}>
                      <td className="whitespace-normal">
                        <div className="max-w-[18rem] break-all font-mono text-xs text-stone-900">{r.reference}</div>
                        {r.record_dir && <div className="mt-0.5 font-mono text-xs text-stone-500">in {r.record_dir}/</div>}
                      </td>
                      <td>
                        <ArrowRight className="h-4 w-4 text-stone-400" />
                      </td>
                      <td>
                        {r.path ? (
                          <div className="flex items-center gap-3">
                            <Thumb
                              src={r.asset_id && isImagePath(r.path) ? assetThumbUrl(r.asset_id, 160) : null}
                              href={r.asset_id ? assetUrl(r.asset_id) : undefined}
                              alt={r.path}
                              size={56}
                            />
                            <div className="min-w-0">
                              <div className="max-w-[16rem] truncate font-mono text-xs text-stone-800" title={r.path}>
                                {r.path}
                              </div>
                              {r.sha256 && <div className="font-mono text-xs text-stone-400">sha256 {r.sha256.slice(0, 12)}</div>}
                            </div>
                          </div>
                        ) : (
                          <div className="whitespace-normal text-xs text-stone-500">
                            {r.hint ?? "No file matched."}
                            {r.candidates.length > 0 && (
                              <div className="mt-1 font-mono text-stone-600">
                                {r.candidates.slice(0, 3).join(", ")}
                                {r.candidates.length > 3 && ` +${r.candidates.length - 3}`}
                              </div>
                            )}
                          </div>
                        )}
                      </td>
                      <td>
                        <Badge tone={m?.tone ?? "neutral"} title={m?.hint}>
                          {m?.label ?? r.status}
                        </Badge>
                        {r.method && <div className="mt-1 max-w-[14rem] truncate text-xs text-stone-500">{r.method}</div>}
                      </td>
                      <td className="text-right tabular-nums">{fmtInt(r.occurrences)}</td>
                    </tr>
                  );
                })}
                {!refs.data!.items.length && (
                  <tr>
                    <td colSpan={5} className="py-12 text-center text-sm text-stone-500">
                      {total ? "No references match." : "This version has no asset references."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <Pagination total={refs.data!.total} limit={limit} offset={offset} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
