import clsx from "clsx";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight } from "lucide-react";
import { Fragment, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { ErrorState, Spinner } from "@/components/ui/States";
import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";
import type { PreviewResult } from "@/lib/api/types";
import { fmtInt, matchesQuery } from "@/lib/format";

import { SampleBody } from "../datasets/SampleView";

type Show = "all" | "valid" | "invalid";

export function PreviewStep({
  preview,
  loading,
  error,
  rawRows,
}: {
  preview: PreviewResult | undefined;
  loading: boolean;
  error: unknown;
  rawRows: { row: Record<string, unknown> }[];
}) {
  const [q, setQ] = useState("");
  const [show, setShow] = useState<Show>("all");
  const [open, setOpen] = useState<number | null>(null);
  if (error) return <ErrorState error={error} />;
  if (!preview) return <Spinner label="Applying mapping to preview rows…" />;

  const rows = preview.samples.filter(
    (s) =>
      (show === "all" || (show === "valid" ? s.valid : !s.valid)) &&
      matchesQuery(q, s.sample?.external_id, JSON.stringify(s.sample?.input ?? {}), JSON.stringify(s.sample?.reference ?? {}), s.issues.map((i) => i.message).join(" "), s.file),
  );
  const pct = preview.rows ? (preview.valid / preview.rows) * 100 : 0;

  return (
    <div className="space-y-5">
      {preview.mapping_errors.length > 0 && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-5 py-4 text-sm text-rose-800">
          <div className="mb-1 font-medium">The mapping is incomplete</div>
          <ul className="list-disc space-y-0.5 pl-5 text-xs">
            {preview.mapping_errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-4">
        {[
          ["Preview rows", fmtInt(preview.rows), "text-stone-900"],
          ["Valid", fmtInt(preview.valid), "text-emerald-700"],
          ["Invalid", fmtInt(preview.invalid), preview.invalid ? "text-rose-700" : "text-stone-900"],
          ["Pass rate", `${pct.toFixed(0)}%`, pct >= 90 ? "text-emerald-700" : pct >= 50 ? "text-amber-700" : "text-rose-700"],
        ].map(([label, value, tone]) => (
          <div key={label} className="bg-white px-5 py-4">
            <div className="text-xs text-stone-500">{label}</div>
            <div className={clsx("mt-1 text-2xl font-semibold tabular-nums", tone)}>{value}</div>
          </div>
        ))}
      </div>

      {preview.issues.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-stone-500">Issues:</span>
          {preview.issues.map((i) => (
            <Badge key={i.code} tone="red">
              {i.label} · {i.count}
            </Badge>
          ))}
        </div>
      )}

      <div className="overflow-hidden rounded-lg border border-line bg-white">
        <TableToolbar
          q={q}
          onQ={setQ}
          placeholder="Search preview rows"
          summary={
            <>
              Splits in preview: {Object.entries(preview.splits).map(([k, n]) => `${k} ${n}`).join(" · ") || "—"} · the full file is validated during the import.
            </>
          }
        >
          <SelectControl<Show>
            label="Show"
            value={show}
            onChange={setShow}
            options={[
              { value: "all", label: "All rows" },
              { value: "valid", label: "Valid only" },
              { value: "invalid", label: "Invalid only" },
            ]}
          />
        </TableToolbar>
        {loading && <div className="h-0.5 animate-pulse bg-brand-500" />}
        <div className="overflow-x-auto">
          <table className="table-base">
            <thead>
              <tr>
                <th className="w-8" />
                <th className="w-24">Row</th>
                <th>Canonical sample</th>
                <th className="w-64">Result</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <Fragment key={s.row}>
                  <tr className="cursor-pointer" onClick={() => setOpen(open === s.row ? null : s.row)}>
                    <td className="align-top text-stone-400">{open === s.row ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}</td>
                    <td className="align-top">
                      <div className="font-mono text-xs">{s.row}</div>
                      <div className="max-w-[6rem] truncate text-xs text-stone-500" title={s.file}>
                        {s.file}
                      </div>
                    </td>
                    <td className="whitespace-normal align-top text-sm">
                      {s.sample ? (
                        <>
                          <div className="mb-1.5 flex flex-wrap gap-1">
                            <Badge className="font-mono">{s.sample.external_id}</Badge>
                            <Badge>{s.sample.split}</Badge>
                            {s.sample.subset && <Badge tone="brand">{s.sample.subset}</Badge>}
                            {s.sample.assets.map((a) => (
                              <Badge key={a.path} tone="amber">
                                {a.kind}: {a.path.split("/").pop()}
                              </Badge>
                            ))}
                          </div>
                          <SampleBody input={s.sample.input} reference={s.sample.reference} compact={open !== s.row} />
                        </>
                      ) : (
                        <div>
                          <div className="mb-1 text-xs text-stone-500">Source row (could not be normalized)</div>
                          <code className="line-clamp-3 break-all font-mono text-xs text-stone-700">{JSON.stringify(rawRows[s.row - 1]?.row ?? {})}</code>
                        </div>
                      )}
                    </td>
                    <td className="whitespace-normal align-top">
                      {s.valid ? (
                        <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Valid
                        </span>
                      ) : (
                        <ul className="space-y-1">
                          {s.issues.map((i, k) => (
                            <li key={k} className="flex gap-1.5 text-xs text-rose-700">
                              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" /> {i.message}
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
                  </tr>
                  {open === s.row && (
                    <tr>
                      <td />
                      <td colSpan={3} className="whitespace-normal bg-stone-50/60">
                        <pre className="code-block max-h-72 overflow-auto">
                          {JSON.stringify(
                            s.sample
                              ? { source: rawRows[s.row - 1]?.row, input: s.sample.input, reference: s.sample.reference, metadata: s.sample.metadata }
                              : { source: rawRows[s.row - 1]?.row },
                            null,
                            2,
                          )}
                        </pre>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
              {!rows.length && (
                <tr>
                  <td colSpan={4} className="py-10 text-center text-sm text-stone-500">
                    No preview rows match.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
