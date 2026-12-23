import clsx from "clsx";
import { Check, Circle, ExternalLink, Loader2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Pagination } from "@/components/ui/Pagination";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { usePaged } from "@/hooks/usePaged";
import { useCollection } from "@/hooks/queries";
import type { CollectionReport as Report, DatasetImport, MatchStatus } from "@/lib/api/types";
import { fmtBytes, fmtInt, matchesQuery } from "@/lib/format";

import { countProblems, MATCH, STATUS_ORDER } from "./matchStatus";
import { StatStrip } from "./StructureStep";

const STAGES = ["fetching", "resolving", "hashing", "uploading", "datasets", "linking", "finalizing"] as const;
type Stage = (typeof STAGES)[number];
const LABEL: Record<Stage, string> = {
  fetching: "Opening the archive",
  resolving: "Matching asset references",
  hashing: "Fingerprinting files",
  uploading: "Uploading files (each unique file once)",
  datasets: "Writing datasets",
  linking: "Linking files to datasets",
  finalizing: "Finalizing the collection",
};
const stageOf = (s: string | undefined): Stage => {
  if (!s) return "fetching";
  if (s.startsWith("dataset ") || s.startsWith("storing ") || ["validating", "sampling", "writing"].includes(s)) return "datasets";
  if (s.startsWith("linking")) return "linking";
  return (STAGES as readonly string[]).includes(s) ? (s as Stage) : "fetching";
};
const frac = (a?: number, b?: number) => (a && b ? Math.min(1, a / b) : 0);

export function CollectionProgress({ imp }: { imp: DatasetImport }) {
  const p = imp.progress;
  const stage = stageOf(p.stage);
  const current = imp.status === "queued" ? -1 : STAGES.indexOf(stage);
  const pct =
    imp.status === "queued"
      ? null
      : {
          fetching: 2,
          resolving: 5,
          hashing: 5 + 15 * frac(p.files_hashed, p.files_total),
          uploading: 20 + 40 * frac(p.blobs_uploaded, p.blobs_total),
          datasets: 60 + 35 * frac(p.rows_written, p.rows_selected),
          linking: 96,
          finalizing: 98,
        }[stage];
  const detail: Partial<Record<Stage, string>> = {
    hashing: p.files_total ? `${fmtInt(p.files_hashed)} / ${fmtInt(p.files_total)} files` : undefined,
    uploading: p.blobs_total
      ? `${fmtInt(p.blobs_uploaded)} / ${fmtInt(p.blobs_total)} · ${fmtBytes(p.bytes_uploaded)} sent${p.blobs_new !== undefined ? ` · ${fmtInt(p.blobs_total - p.blobs_new)} already stored` : ""}`
      : undefined,
    datasets: p.stage && stage === "datasets" ? `${p.stage.replace(/^(dataset|storing) /, "")} · ${fmtInt(p.rows_written ?? p.rows_read)} rows` : undefined,
  };
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="rounded-lg border border-line bg-white p-6">
        <div className="mb-2 flex items-center justify-between text-sm">
          <span className="font-medium text-stone-900">{imp.status === "queued" ? "Waiting for a worker…" : LABEL[stage]}</span>
          <span className="tabular-nums text-stone-500">{pct !== null ? `${Math.round(pct)}%` : ""}</span>
        </div>
        <div className="h-2 overflow-hidden rounded-full bg-stone-100">
          <div className={clsx("h-full bg-brand-600 transition-all duration-700", pct === null && "w-1/3 animate-pulse")} style={pct !== null ? { width: `${Math.max(pct, 2)}%` } : undefined} />
        </div>
        <ol className="mt-6 space-y-3">
          {STAGES.map((s, i) => (
            <li key={s} className="flex items-center gap-3 text-sm">
              {i < current ? <Check className="h-4 w-4 text-emerald-600" /> : i === current ? <Loader2 className="h-4 w-4 animate-spin text-brand-600" /> : <Circle className="h-4 w-4 text-stone-300" />}
              <span className={clsx(i === current ? "font-medium text-stone-900" : i < current ? "text-stone-700" : "text-stone-400")}>{LABEL[s]}</span>
              {i === current && detail[s] && <span className="text-xs tabular-nums text-stone-500">{detail[s]}</span>}
            </li>
          ))}
        </ol>
        {imp.attempts > 1 && <p className="mt-5 text-xs text-amber-700">Attempt {imp.attempts} — resuming from the last checkpoint. {imp.error}</p>}
        {imp.cancel_requested && <p className="mt-5 text-xs text-stone-500">Cancelling at the next checkpoint — finished work is kept and a retry resumes from there.</p>}
      </div>
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line">
        {(
          [
            ["Files uploaded", p.blobs_uploaded],
            ["Rows read", p.rows_read],
            ["Valid", p.rows_valid],
            ["Written", p.rows_written],
          ] as [string, number | undefined][]
        ).map(([label, v]) => (
          <div key={label} className="bg-white px-4 py-3">
            <div className="text-xs text-stone-500">{label}</div>
            <div className="mt-0.5 text-lg font-semibold tabular-nums">{fmtInt(v)}</div>
          </div>
        ))}
        <div className="col-span-2 bg-white px-4 py-3 text-xs text-stone-500">{p.elapsed_s ? `${p.elapsed_s}s elapsed` : "starting…"}</div>
      </div>
    </div>
  );
}

function StatusBadges({ by }: { by: Partial<Record<MatchStatus, number>> | undefined }) {
  return (
    <div className="flex flex-wrap gap-1">
      {STATUS_ORDER.filter((s) => by?.[s]).map((s) => (
        <Badge key={s} tone={MATCH[s].tone} title={MATCH[s].hint}>
          {MATCH[s].label} {fmtInt(by![s])}
        </Badge>
      ))}
    </div>
  );
}

export function CollectionReportView({ imp }: { imp: DatasetImport }) {
  const r = imp.report as Report;
  const collection = useCollection(imp.collection_slug);
  const slugById = new Map((collection.data?.datasets ?? []).map((d) => [d.id, d.slug]));
  const [q, setQ] = useState("");
  const issues = Object.entries(r.dataset_reports ?? {}).flatMap(([key, rep]) =>
    (rep.issues ?? []).flatMap((i) => i.examples.map((e) => ({ ...e, key, label: i.label }))),
  );
  const names = new Map((r.datasets ?? []).map((d) => [d.key, d.name]));
  const shown = usePaged(
    issues.filter((e) => matchesQuery(q, names.get(e.key), e.label, e.message, e.file, e.field, String(e.row))),
    50,
    q,
  );
  const t = r.totals;

  return (
    <div className="space-y-5">
      {imp.status === "failed" && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-5 py-4 text-sm text-rose-800">
          <div className="font-medium">Import failed{imp.error_code ? ` · ${imp.error_code}` : ""}</div>
          <div className="mt-1">{imp.error}</div>
          <div className="mt-1 text-xs text-rose-700">Uploaded files and finished datasets are kept. Fix the settings and retry — it resumes where it stopped.</div>
        </div>
      )}
      {t && (
        <StatStrip
          items={[
            ["Datasets", fmtInt(r.datasets?.length)],
            ["Samples written", fmtInt(r.rows_written), "text-brand-700"],
            ["Files", fmtInt(t.files)],
            ["Stored once", fmtInt(t.stored_blobs), undefined],
            ["Referenced", fmtInt(t.referenced), "text-emerald-700"],
            ["Unreferenced kept", fmtInt(t.unreferenced_assets)],
          ]}
        />
      )}

      {!!r.datasets?.length && (
        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <div className="border-b border-line px-5 py-4">
            <h2 className="text-base font-semibold tracking-tight">Datasets</h2>
            <p className="mt-0.5 text-xs text-stone-500">
              {collection.data ? `Collection ${collection.data.name}` : r.collection} · {fmtBytes(t?.asset_bytes)} of assets
              {t?.duplicate_files ? ` · ${fmtInt(t.duplicate_files)} duplicate file(s) stored once` : ""}
              {r.duration_s !== undefined ? ` · finished in ${r.duration_s}s` : ""}
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="table-base table-grid">
              <thead>
                <tr>
                  <th className="rownum">#</th>
                  <th>Dataset</th>
                  <th className="text-right">Rows read</th>
                  <th className="text-right">Written</th>
                  <th className="text-right">Invalid</th>
                  <th>Splits</th>
                  <th>References</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {r.datasets.map((d, i) => {
                  const slug = d.dataset_id ? slugById.get(d.dataset_id) : undefined;
                  const problems = countProblems(d.references?.by_status ?? {});
                  return (
                    <tr key={d.key}>
                      <td className="rownum">{i + 1}</td>
                      <td>
                        <div className="font-medium text-stone-900">{d.name}</div>
                        {slug && <div className="font-mono text-xs text-stone-500">{slug}</div>}
                      </td>
                      <td className="text-right tabular-nums">{fmtInt(d.rows_read)}</td>
                      <td className="text-right tabular-nums">{fmtInt(d.rows_written)}</td>
                      <td className={clsx("text-right tabular-nums", d.invalid_records ? "text-rose-700" : "text-stone-500")}>{fmtInt(d.invalid_records)}</td>
                      <td className="text-xs text-stone-600">{Object.entries(d.splits ?? {}).map(([k, n]) => `${k} ${fmtInt(n)}`).join(" · ")}</td>
                      <td className="whitespace-normal">
                        <StatusBadges by={d.references?.by_status} />
                      </td>
                      <td className="text-right">
                        {slug && (
                          <Link className="link inline-flex items-center gap-1 text-sm" to={`/datasets/${slug}${problems ? "?tab=assets&status=problems" : ""}`}>
                            Open <ExternalLink className="h-3 w-3" />
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="overflow-hidden rounded-lg border border-line bg-white">
        <div className="border-b border-line px-5 py-4">
          <h2 className="text-base font-semibold tracking-tight">Validation issues</h2>
          <p className="mt-0.5 text-xs text-stone-500">{issues.length ? `${fmtInt(issues.length)} examples across datasets` : "No issues — every row was valid."}</p>
        </div>
        {issues.length > 0 && (
          <>
            <TableToolbar q={q} onQ={setQ} placeholder="Search issues by dataset, message, file or row" />
            <div className="overflow-x-auto">
              <table className="table-base table-grid">
                <thead>
                  <tr>
                    <th className="rownum">#</th>
                    <th>Dataset</th>
                    <th>Issue</th>
                    <th>Location</th>
                    <th>Message</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.visible.map((e, i) => (
                    <tr key={i}>
                      <td className="rownum">{shown.offset + i + 1}</td>
                      <td className="text-sm">{names.get(e.key) ?? e.key}</td>
                      <td>
                        <Badge tone="red">{e.label}</Badge>
                      </td>
                      <td className="text-xs">
                        <span className="font-mono">{e.file.split("/").pop()}</span> · row {e.row}
                        {e.field && <div className="font-mono text-stone-500">{e.field}</div>}
                      </td>
                      <td className="whitespace-normal text-sm text-stone-700">{e.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination total={shown.total} limit={shown.limit} offset={shown.offset} onChange={shown.setOffset} />
          </>
        )}
      </div>
    </div>
  );
}
