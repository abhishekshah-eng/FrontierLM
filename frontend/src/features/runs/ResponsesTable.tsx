import { Download } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { buttonClass } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Pagination } from "@/components/ui/Pagination";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";
import { useRunResponses } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { runsApi } from "@/lib/api/endpoints";
import type { ResponseRow } from "@/lib/api/types";
import { fmtInt, fmtMs, fmtUsd } from "@/lib/format";

import { ResponseDrawer } from "./ResponseDrawer";

const LIMIT = 50;
type StatusFilter = "" | "succeeded" | "failed" | "open";

const STATUS_TONE: Record<string, "green" | "red" | "neutral" | "amber"> = {
  succeeded: "green",
  failed: "red",
  running: "amber",
  queued: "neutral",
  pending: "neutral",
  cancelled: "neutral",
};

/** One line of JSON/text for a table cell. */
const oneLine = (s: string | null) => (s ?? "").replace(/\s+/g, " ").trim();

export function ResponsesTable({
  runId,
  live,
}: {
  runId: string;
  live: boolean;
}) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<StatusFilter>("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const q = useDebounced(search, 300);
  const query = useMemo(
    () => ({
      status: status || undefined,
      search: q || undefined,
      limit: LIMIT,
      offset,
    }),
    [status, q, offset],
  );
  const page = useRunResponses(runId, query, live);
  const rows: ResponseRow[] = page.data?.items ?? [];
  const idx = rows.findIndex((r) => r.job_id === open);

  return (
    <Card>
      <CardHeader
        title="Responses"
        subtitle="Every record of the run: the reference answer, the model's raw response, tokens, latency and cost. Click a row to see the image and compare."
        actions={
          <>
            <a
              className={buttonClass("secondary", "sm")}
              href={runsApi.exportUrl(runId, "csv")}
              download
            >
              <Download className="h-3.5 w-3.5" /> CSV
            </a>
            <a
              className={buttonClass("secondary", "sm")}
              href={runsApi.exportUrl(runId, "jsonl")}
              download
            >
              <Download className="h-3.5 w-3.5" /> JSONL
            </a>
          </>
        }
      />
      <TableToolbar
        q={search}
        onQ={(v) => {
          setSearch(v);
          setOffset(0);
        }}
        placeholder="Search record ID or response text"
      >
        <SelectControl<StatusFilter>
          label="Status"
          value={status}
          onChange={(v) => {
            setStatus(v);
            setOffset(0);
          }}
          options={[
            { value: "", label: "All statuses" },
            { value: "succeeded", label: "Responded" },
            { value: "failed", label: "Failed" },
            { value: "open", label: "In progress" },
          ]}
        />
      </TableToolbar>
      {page.isLoading ? (
        <Spinner />
      ) : page.error ? (
        <ErrorState error={page.error} />
      ) : !rows.length ? (
        <EmptyState
          title="No responses match"
          description={
            search || status
              ? "Clear the search or filter."
              : "Responses appear here as the run progresses."
          }
        />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th className="w-10">#</th>
                  <th>Record</th>
                  <th>Reference</th>
                  <th>Response</th>
                  <th>Status</th>
                  <th className="text-right">In</th>
                  <th className="text-right">Out</th>
                  <th className="text-right">Latency</th>
                  <th className="text-right">Cost</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr
                    key={r.job_id}
                    className="cursor-pointer"
                    onClick={() => setOpen(r.job_id)}
                  >
                    <td className="tabular-nums text-stone-500">
                      {offset + i + 1}
                    </td>
                    <td className="font-mono text-xs text-stone-900">
                      {r.external_id}
                    </td>
                    <td
                      className="max-w-[18rem] truncate font-mono text-xs text-stone-700"
                      title={r.reference ?? ""}
                    >
                      {oneLine(r.reference) || "—"}
                    </td>
                    <td
                      className="max-w-[18rem] truncate font-mono text-xs text-stone-900"
                      title={r.response ?? r.error_message ?? ""}
                    >
                      {r.response !== null ? (
                        oneLine(r.response) || (
                          <span className="italic text-stone-400">empty</span>
                        )
                      ) : r.error_code ? (
                        <span className="text-rose-700">{r.error_code}</span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      <Badge tone={STATUS_TONE[r.status] ?? "neutral"}>
                        {r.status === "succeeded" ? "responded" : r.status}
                      </Badge>
                    </td>
                    <td className="text-right tabular-nums">
                      {fmtInt(r.input_tokens)}
                    </td>
                    <td
                      className="text-right tabular-nums"
                      title={
                        r.reasoning_tokens
                          ? `${r.output_tokens} answer + ${r.reasoning_tokens} thinking`
                          : undefined
                      }
                    >
                      {r.output_tokens === null
                        ? "—"
                        : fmtInt(
                            (r.output_tokens ?? 0) + (r.reasoning_tokens ?? 0),
                          )}
                    </td>
                    <td className="text-right tabular-nums">
                      {fmtMs(r.latency_ms)}
                    </td>
                    <td className="text-right tabular-nums">
                      {fmtUsd(r.cost_usd, 5)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="border-t border-line px-5 py-3">
            <Pagination
              total={page.data!.total}
              limit={LIMIT}
              offset={offset}
              onChange={setOffset}
            />
            <div className="text-xs text-stone-500">
              {fmtInt(page.data!.total)} records
            </div>
          </div>
        </>
      )}
      <ResponseDrawer
        runId={runId}
        jobId={open}
        onClose={() => setOpen(null)}
        position={
          idx >= 0
            ? `${offset + idx + 1} of ${page.data?.total ?? 0}`
            : undefined
        }
        onPrev={idx > 0 ? () => setOpen(rows[idx - 1].job_id) : undefined}
        onNext={
          idx >= 0 && idx < rows.length - 1
            ? () => setOpen(rows[idx + 1].job_id)
            : undefined
        }
      />
    </Card>
  );
}
