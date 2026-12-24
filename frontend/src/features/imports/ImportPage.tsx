import clsx from "clsx";
import { ArrowLeft, ArrowRight, Check, Circle, FlaskConical, Loader2, RotateCcw, Square, Trash2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button, buttonClass } from "@/components/ui/Button";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { queryKeys, useDatasets, useImport, useImportOptions } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { importsApi } from "@/lib/api/endpoints";
import { isCollectionInspection } from "@/lib/api/types";
import type { DatasetImport, DatasetTarget, MappingSpec, PreviewResult, SamplingSpec, ValidationPolicy } from "@/lib/api/types";
import { fmtBytes, fmtDateTime, fmtInt, matchesQuery } from "@/lib/format";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { SOURCE_LABEL, SourceLogo, sourceDetail, sourceKind } from "../datasets/SourceLogo";
import { CollectionWizard } from "./collection/CollectionWizard";
import { CollectionProgress, CollectionReportView } from "./collection/CollectionRun";
import { ErrorDetails } from "./ErrorDetails";
import { importPercent, STAGE_LABEL, STAGES } from "./importStatus";
import { MappingStep } from "./MappingStep";
import { PreviewStep } from "./PreviewStep";
import { defaultSampling, SamplingStep } from "./SamplingStep";
import { TargetStep } from "./TargetStep";

type Step = "mapping" | "preview" | "sampling" | "target";
const STEPS: { value: Step; label: string; hint: string }[] = [
  { value: "mapping", label: "Map fields", hint: "Schema → canonical format" },
  { value: "preview", label: "Validate & preview", hint: "Check the result" },
  { value: "sampling", label: "Sample", hint: "Full dataset or a subset" },
  { value: "target", label: "Name & create", hint: "Destination and rules" },
];

const emptyMapping = (m: Partial<MappingSpec> | undefined): MappingSpec => ({
  task_type: m?.task_type ?? "short_answer",
  fields: m?.fields ?? [],
  assets: m?.assets ?? [],
  unmapped: m?.unmapped ?? "metadata",
  default_split: m?.default_split ?? "test",
});
const defaultValidation = (v: Partial<ValidationPolicy> | undefined): ValidationPolicy => ({
  on_invalid: v?.on_invalid ?? "skip",
  max_invalid_percent: v?.max_invalid_percent ?? 10,
  dedupe: v?.dedupe ?? "skip_duplicates",
});

// ---- wizard -------------------------------------------------------------------------------------------
function Wizard({ imp }: { imp: DatasetImport }) {
  const qc = useQueryClient();
  const options = useImportOptions();
  const datasets = useDatasets();
  const [params, setParams] = useSearchParams();
  const step = (STEPS.find((s) => s.value === params.get("step"))?.value ?? "mapping") as Step;
  const setStep = (s: Step) => setParams(s === "mapping" ? {} : { step: s }, { replace: true });
  const [mapping, setMapping] = useState<MappingSpec>(() => emptyMapping(imp.mapping));
  const [sampling, setSampling] = useState<SamplingSpec>(() => defaultSampling(imp.sampling));
  const [validation, setValidation] = useState<ValidationPolicy>(() => defaultValidation(imp.validation));
  const [target, setTarget] = useState<DatasetTarget>(() => ({ name: imp.name, ...imp.target }));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const debouncedMapping = useDebounced(mapping, 400);
  const preview = useQuery({
    queryKey: ["imports", imp.id, "preview", debouncedMapping],
    queryFn: () => importsApi.preview(imp.id, debouncedMapping),
    placeholderData: (prev: PreviewResult | undefined) => prev,
  });
  const debouncedSampling = useDebounced(sampling, 300);
  const estimate = useQuery({
    queryKey: ["imports", imp.id, "estimate", debouncedSampling],
    queryFn: () => importsApi.estimate(imp.id, debouncedSampling),
    enabled: sampling.enabled && sampling.size > 0,
    retry: false,
  });

  const splits = useMemo(() => {
    const fromPreview = Object.keys(preview.data?.splits ?? {});
    const fromFiles = (imp.inspection.data_files ?? []).map((f) => f.split_hint).filter(Boolean) as string[];
    return [...new Set([...fromFiles, ...fromPreview])].sort();
  }, [preview.data, imp.inspection.data_files]);
  const hasSubsets = mapping.fields.some((f) => f.target === "subset");
  const hasCategories = mapping.fields.some((f) => f.target === "category");
  const passRate = preview.data?.rows ? (preview.data.valid / preview.data.rows) * 100 : null;
  const stepIndex = STEPS.findIndex((s) => s.value === step);

  const body = () => ({ mapping, sampling, validation, target: target.existing_slug ? { existing_slug: target.existing_slug } : target });
  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await importsApi.configure(imp.id, body());
      return true;
    } catch (e) {
      setError(e);
      return false;
    } finally {
      setSaving(false);
    }
  };
  const go = async (next: Step) => {
    if (await save()) setStep(next);
  };
  const start = async () => {
    setSaving(true);
    setError(null);
    try {
      const updated = await importsApi.start(imp.id, body());
      qc.setQueryData(queryKeys.importItem(imp.id), updated);
      void qc.invalidateQueries({ queryKey: ["imports"] });
    } catch (e) {
      setError(e);
    } finally {
      setSaving(false);
    }
  };

  if (!options.data) return <Spinner />;
  const resetSuggestion = () => imp.suggestion.mapping && setMapping(emptyMapping(imp.suggestion.mapping));

  return (
    <div className="space-y-5">
      <nav className="grid overflow-hidden rounded-lg border border-line bg-white sm:grid-cols-4">
        {STEPS.map((s, i) => (
          <button
            key={s.value}
            onClick={() => (i < stepIndex ? setStep(s.value) : i > stepIndex ? void go(s.value) : undefined)}
            className={clsx(
              "flex items-center gap-3 border-line px-5 py-3.5 text-left transition-colors sm:border-l sm:first:border-l-0",
              s.value === step ? "bg-stone-50" : "hover:bg-stone-50/60",
            )}
          >
            <span
              className={clsx(
                "flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold",
                i < stepIndex ? "border-brand-700 bg-brand-700 text-white" : i === stepIndex ? "border-brand-700 text-brand-700" : "border-stone-300 text-stone-500",
              )}
            >
              {i < stepIndex ? <Check className="h-3.5 w-3.5" /> : i + 1}
            </span>
            <span className="min-w-0">
              <span className={clsx("block text-sm", s.value === step ? "font-semibold text-stone-900" : "font-medium text-stone-700")}>{s.label}</span>
              <span className="block truncate text-xs text-stone-500">{s.hint}</span>
            </span>
          </button>
        ))}
      </nav>

      {step === "mapping" && (
        <MappingStep mapping={mapping} onChange={setMapping} inspection={imp.inspection} notes={imp.suggestion.notes ?? []} options={options.data} onResetSuggestion={resetSuggestion} />
      )}
      {step === "preview" && (
        <PreviewStep preview={preview.data} loading={preview.isFetching} error={preview.error} rawRows={imp.inspection.preview_rows ?? []} />
      )}
      {step === "sampling" && (
        <SamplingStep
          sampling={sampling}
          onChange={setSampling}
          totalRows={imp.inspection.total_rows}
          splits={splits}
          estimate={estimate.data}
          hasSubsets={hasSubsets}
          hasCategories={hasCategories}
        />
      )}
      {step === "target" && (
        <TargetStep
          target={target}
          onTarget={setTarget}
          validation={validation}
          onValidation={setValidation}
          datasets={datasets.data ?? []}
          mapping={mapping}
          sampling={sampling}
          totalRows={imp.inspection.total_rows}
          previewPassRate={passRate}
          previewInvalidPercent={preview.data?.rows ? (preview.data.invalid / preview.data.rows) * 100 : null}
        />
      )}

      {!!error && <ErrorDetails error={error} />}

      <div className="sticky bottom-4 z-10 flex items-center justify-between gap-3 rounded-lg border border-line bg-white/95 px-4 py-3 shadow-[0_4px_16px_rgba(28,25,23,0.06)] backdrop-blur">
        <Button variant="secondary" onClick={() => setStep(STEPS[stepIndex - 1].value)} disabled={stepIndex === 0}>
          <ArrowLeft className="h-4 w-4" /> Back
        </Button>
        <div className="flex items-center gap-3">
          {step !== "preview" && passRate !== null && (
            <span className={clsx("text-xs", passRate >= 90 ? "text-emerald-700" : "text-amber-700")}>
              Preview: {preview.data!.valid}/{preview.data!.rows} rows valid
            </span>
          )}
          {step === "target" ? (
            <Button onClick={start} loading={saving}>
              Start import <ArrowRight className="h-4 w-4" />
            </Button>
          ) : (
            <Button onClick={() => go(STEPS[stepIndex + 1].value)} loading={saving}>
              Continue <ArrowRight className="h-4 w-4" />
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

// ---- progress -----------------------------------------------------------------------------------------
function ProgressView({ imp }: { imp: DatasetImport }) {
  const p = imp.progress;
  const pct = importPercent(imp.status, p, imp.inspection.total_rows);
  const current = imp.status === "queued" ? -1 : STAGES.indexOf((p.stage ?? "fetching") as (typeof STAGES)[number]);
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="rounded-lg border border-line bg-white p-6">
        <div className="mb-2 flex items-center justify-between text-sm">
          <span className="font-medium text-stone-900">{imp.status === "queued" ? "Waiting for a worker…" : STAGE_LABEL[p.stage ?? ""] ?? p.stage}</span>
          <span className="tabular-nums text-stone-500">{pct !== null ? `${Math.round(pct)}%` : ""}</span>
        </div>
        <div className="h-2 overflow-hidden rounded-full bg-stone-100">
          <div className={clsx("h-full bg-brand-600 transition-all duration-700", pct === null && "w-1/3 animate-pulse")} style={pct !== null ? { width: `${Math.max(pct, 2)}%` } : undefined} />
        </div>
        <ol className="mt-6 space-y-3">
          {STAGES.map((s, i) => (
            <li key={s} className="flex items-center gap-3 text-sm">
              {i < current ? (
                <Check className="h-4 w-4 text-emerald-600" />
              ) : i === current ? (
                <Loader2 className="h-4 w-4 animate-spin text-brand-600" />
              ) : (
                <Circle className="h-4 w-4 text-stone-300" />
              )}
              <span className={clsx(i === current ? "font-medium text-stone-900" : i < current ? "text-stone-700" : "text-stone-400")}>{STAGE_LABEL[s]}</span>
            </li>
          ))}
        </ol>
        {imp.attempts > 1 && <p className="mt-5 text-xs text-amber-700">Attempt {imp.attempts} — {imp.error}</p>}
        {imp.cancel_requested && <p className="mt-5 text-xs text-stone-500">Cancelling at the next checkpoint…</p>}
      </div>
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line">
        {[
          ["Rows read", p.rows_read],
          ["Valid", p.rows_valid],
          ["Invalid", p.rows_invalid],
          ["Written", p.rows_written],
        ].map(([label, v]) => (
          <div key={label as string} className="bg-white px-4 py-3">
            <div className="text-xs text-stone-500">{label}</div>
            <div className="mt-0.5 text-lg font-semibold tabular-nums">{fmtInt(v as number | undefined)}</div>
          </div>
        ))}
        <div className="col-span-2 bg-white px-4 py-3 text-xs text-stone-500">
          {p.rows_per_s ? `${fmtInt(p.rows_per_s)} rows/s · ` : ""}
          {p.elapsed_s ? `${p.elapsed_s}s elapsed` : "starting…"}
        </div>
      </div>
    </div>
  );
}

// ---- report -------------------------------------------------------------------------------------------
function ReportView({ imp }: { imp: DatasetImport }) {
  const r = imp.report;
  const [q, setQ] = useState("");
  const examples = (r.issues ?? []).flatMap((i) => i.examples.map((e) => ({ ...e, code: i.code, label: i.label })));
  const shown = examples.filter((e) => matchesQuery(q, e.label, e.message, e.file, e.field, String(e.row)));
  const strata = Object.entries(r.sampling?.strata ?? {});
  const tiles: [string, number | undefined, string?][] = [
    ["Rows read", r.rows_read],
    ["Valid", r.rows_valid, "text-emerald-700"],
    ["Invalid (skipped)", r.invalid_records, r.invalid_records ? "text-rose-700" : undefined],
    ["Duplicates skipped", r.duplicates_skipped],
    ["Records written", r.rows_written, "text-brand-700"],
  ];
  return (
    <div className="space-y-5">
      {imp.status === "failed" && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-5 py-4 text-sm text-rose-800">
          <div className="font-medium">Import failed{imp.error_code ? ` · ${imp.error_code}` : ""}</div>
          <div className="mt-1">{imp.error}</div>
        </div>
      )}
      {r.identical_to_version && (
        <div className="rounded-lg border border-sky-200 bg-sky-50 px-5 py-3 text-sm text-sky-800">
          The result was identical to existing version v{r.identical_to_version}, so that version was reused — no duplicate was stored.
        </div>
      )}
      {r.rows_read !== undefined && (
        <div className="grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-5">
          {tiles.map(([label, v, tone]) => (
            <div key={label} className="bg-white px-5 py-4">
              <div className="text-xs text-stone-500">{label}</div>
              <div className={clsx("mt-1 text-2xl font-semibold tabular-nums", tone ?? "text-stone-900")}>{fmtInt(v)}</div>
            </div>
          ))}
        </div>
      )}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <div className="border-b border-line px-5 py-4">
            <h2 className="text-base font-semibold tracking-tight">Validation issues</h2>
            <p className="mt-0.5 text-xs text-stone-500">
              {(r.issues ?? []).map((i) => `${i.label}: ${fmtInt(i.count)}`).join(" · ") || "No issues — every row was valid."}
            </p>
          </div>
          {examples.length > 0 && (
            <>
              <TableToolbar q={q} onQ={setQ} placeholder="Search issues by message, file or row" />
              <div className="max-h-[32rem] overflow-auto">
                <table className="table-base">
                  <thead>
                    <tr>
                      <th>Issue</th>
                      <th>Location</th>
                      <th>Message</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((e, i) => (
                      <tr key={i}>
                        <td>
                          <Badge tone="red">{e.label}</Badge>
                        </td>
                        <td className="text-xs">
                          <span className="font-mono">{e.file}</span> · row {e.row}
                          {e.field && <div className="font-mono text-stone-500">{e.field}</div>}
                        </td>
                        <td className="whitespace-normal text-sm text-stone-700">{e.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="border-t border-line px-5 py-2 text-xs text-stone-500">Up to 25 examples per issue type are kept.</p>
            </>
          )}
        </div>

        <div className="space-y-5">
          <div className="rounded-lg border border-line bg-white">
            <div className="border-b border-line px-5 py-4">
              <h2 className="text-base font-semibold tracking-tight">Sampling</h2>
            </div>
            <dl className="divide-y divide-line px-5 text-sm">
              {r.sampling?.enabled ? (
                <>
                  <div className="flex justify-between py-2">
                    <dt className="text-stone-500">Method</dt>
                    <dd>{r.sampling.method}</dd>
                  </div>
                  <div className="flex justify-between py-2">
                    <dt className="text-stone-500">Seed</dt>
                    <dd className="font-mono">{r.sampling.seed_used}</dd>
                  </div>
                  <div className="flex justify-between py-2">
                    <dt className="text-stone-500">Selected</dt>
                    <dd className="tabular-nums">
                      {fmtInt(r.sampling.selected)} of {fmtInt(r.sampling.population)}
                    </dd>
                  </div>
                </>
              ) : (
                <div className="py-2 text-stone-600">{r.rows_read !== undefined ? "Entire dataset imported." : "—"}</div>
              )}
            </dl>
            {strata.length > 0 && (
              <div className="max-h-64 overflow-auto border-t border-line">
                <table className="table-base">
                  <thead>
                    <tr>
                      <th>Stratum</th>
                      <th className="text-right">Kept</th>
                    </tr>
                  </thead>
                  <tbody>
                    {strata.map(([k, v]) => (
                      <tr key={k}>
                        <td className="max-w-[12rem] truncate text-xs">{k}</td>
                        <td className="text-right text-xs tabular-nums">
                          {fmtInt(v.selected)} / {fmtInt(v.population)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
          {r.splits && (
            <div className="rounded-lg border border-line bg-white px-5 py-4 text-sm">
              <div className="mb-2 font-semibold">Splits</div>
              {Object.entries(r.splits).map(([k, n]) => (
                <div key={k} className="flex justify-between py-0.5">
                  <span className="text-stone-600">{k}</span>
                  <span className="tabular-nums">{fmtInt(n)}</span>
                </div>
              ))}
              {!!r.assets_bytes_written && <div className="mt-2 text-xs text-stone-500">{fmtBytes(r.assets_bytes_written)} of media stored</div>}
              {r.duration_s !== undefined && <div className="mt-1 text-xs text-stone-500">Finished in {r.duration_s}s</div>}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ---- page -----------------------------------------------------------------------------------------------
export function ImportPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const imp = useImport(id);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);
  const [editing, setEditing] = useState(false);
  const prevStatus = useRef<string | undefined>(undefined);

  useEffect(() => {
    const s = imp.data?.status;
    if (prevStatus.current && prevStatus.current !== s && (s === "completed" || s === "failed")) {
      void qc.invalidateQueries({ queryKey: queryKeys.datasets });
      void qc.invalidateQueries({ queryKey: ["imports"] });
    }
    prevStatus.current = s;
  }, [imp.data?.status, qc]);

  if (imp.isLoading) return <Spinner />;
  if (imp.error) return <ErrorState error={imp.error} />;
  const d = imp.data!;
  const kind = sourceKind({ type: d.source_type, ...d.source });

  const act = async (fn: () => Promise<DatasetImport | void>, after?: () => void) => {
    setBusy(true);
    setActionError(null);
    try {
      const out = await fn();
      if (out) qc.setQueryData(queryKeys.importItem(d.id), out);
      void qc.invalidateQueries({ queryKey: ["imports"] });
      after?.();
    } catch (e) {
      setActionError(e);
    } finally {
      setBusy(false);
    }
  };

  const configurable = d.status === "configuring" || (editing && (d.status === "failed" || d.status === "cancelled") && !!d.inspection.schema);
  const collection = isCollectionInspection(d.inspection);
  const rechecking = collection && d.progress.stage === "resolving";
  const running = d.status === "queued" || d.status === "processing";

  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            <SourceLogo kind={kind} /> {d.target.existing_slug ? `${d.name} → ${d.target.existing_slug}` : d.name}
          </span>
        }
        meta={
          <MetaLine
            items={[
              <StatusBadge key="s" status={d.status} />,
              `${SOURCE_LABEL[kind]} · ${sourceDetail({ type: d.source_type, ...d.source })}`,
              ...(d.inspection.total_rows ? [[fmtInt(d.inspection.total_rows), "rows"] as [string, string]] : []),
              ...(d.files.length ? [[d.files.length, d.files.length === 1 ? "file" : "files"] as [number, string]] : []),
              `Created ${fmtDateTime(d.created_at)}`,
            ]}
          />
        }
        actions={
          <>
            {running && (
              <Button variant="secondary" loading={busy} disabled={d.cancel_requested} onClick={() => act(() => importsApi.cancel(d.id))}>
                <Square className="h-3.5 w-3.5" /> Cancel
              </Button>
            )}
            {(d.status === "failed" || d.status === "cancelled") && !editing && (
              <>
                {d.inspection.schema && (
                  <Button variant="secondary" onClick={() => setEditing(true)}>
                    Edit settings
                  </Button>
                )}
                <Button loading={busy} onClick={() => act(() => importsApi.retry(d.id))}>
                  <RotateCcw className="h-4 w-4" /> Retry
                </Button>
              </>
            )}
            {["configuring", "failed", "cancelled"].includes(d.status) && (
              <Button variant="ghost" loading={busy} onClick={() => act(() => importsApi.cancel(d.id).catch(() => d).then(() => importsApi.remove(d.id)), () => navigate("/datasets?tab=imports"))}>
                <Trash2 className="h-4 w-4" /> Discard
              </Button>
            )}
            {d.status === "completed" && collection && d.collection_slug && (
              <Link to={`/experiments/new?collection=${d.collection_slug}`} className={buttonClass("primary")}>
                <FlaskConical className="h-4 w-4" /> Run benchmark
              </Link>
            )}
            {d.status === "completed" && !collection && d.dataset_slug && (
              <>
                <Link to={`/datasets/${d.dataset_slug}?v=${d.dataset_version}`} className={buttonClass("secondary")}>
                  View dataset
                </Link>
                <Link to={`/experiments/new?dataset=${d.dataset_slug}`} className={buttonClass("primary")}>
                  <FlaskConical className="h-4 w-4" /> Run benchmark
                </Link>
              </>
            )}
          </>
        }
      />
      {!!actionError && (
        <div className="mb-5">
          <ErrorDetails error={actionError} />
        </div>
      )}

      {d.status === "inspecting" ? (
        <div className="rounded-lg border border-line bg-white p-10 text-center">
          <Loader2 className="mx-auto h-6 w-6 animate-spin text-brand-600" />
          <div className="mt-3 text-sm font-medium text-stone-900">
            {rechecking ? "Re-checking asset references with your changes…" : "Reading the source and detecting its schema…"}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {rechecking ? "The archive index is reused, so this is quick." : "Large archives are indexed without unpacking; this can take a minute."}
          </div>
        </div>
      ) : d.status === "uploading" ? (
        <div className="rounded-lg border border-line bg-white p-8 text-center text-sm text-stone-600">
          This upload was not finished. <Link className="link" to="/datasets/import">Start a new upload</Link>.
        </div>
      ) : configurable ? (
        collection ? <CollectionWizard imp={d} /> : <Wizard imp={d} />
      ) : running ? (
        collection ? <CollectionProgress imp={d} /> : <ProgressView imp={d} />
      ) : collection ? (
        <CollectionReportView imp={d} />
      ) : (
        <ReportView imp={d} />
      )}
    </>
  );
}
