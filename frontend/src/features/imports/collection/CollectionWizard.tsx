import clsx from "clsx";
import { ArrowLeft, ArrowRight, Check, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/Button";
import { Spinner } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { queryKeys, useImportOptions } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { importsApi } from "@/lib/api/endpoints";
import type { CollectionInspection, CollectionPlan, DatasetImport, MappingSpec, PreviewResult, SamplingSpec, ValidationPolicy } from "@/lib/api/types";

import { ErrorDetails } from "../ErrorDetails";
import { MappingStep } from "../MappingStep";
import { PreviewStep } from "../PreviewStep";
import { defaultSampling, SamplingStep } from "../SamplingStep";
import { CreateStep } from "./CreateStep";
import { countProblems } from "./matchStatus";
import { checkSignature, emptyMapping, included, normalizePlan, updateDataset } from "./plan";
import { ReferencesStep } from "./ReferencesStep";
import { StructureStep } from "./StructureStep";

type Step = "structure" | "references" | "mapping" | "preview" | "sampling" | "create";
const STEPS: { value: Step; label: string; hint: string }[] = [
  { value: "structure", label: "Structure", hint: "Datasets, splits, files" },
  { value: "references", label: "Assets", hint: "Reference matching" },
  { value: "mapping", label: "Map fields", hint: "Per dataset" },
  { value: "preview", label: "Preview", hint: "Validate the result" },
  { value: "sampling", label: "Sample", hint: "Full or a subset" },
  { value: "create", label: "Create", hint: "Names and rules" },
];

const defaultValidation = (v: Partial<ValidationPolicy> | undefined): ValidationPolicy => ({
  on_invalid: v?.on_invalid ?? "skip",
  max_invalid_percent: v?.max_invalid_percent ?? 10,
  dedupe: v?.dedupe ?? "skip_duplicates",
});

/** Wizard for a ZIP that holds several JSONL datasets plus the files they reference. */
export function CollectionWizard({ imp }: { imp: DatasetImport }) {
  const qc = useQueryClient();
  const options = useImportOptions();
  const inspection = imp.inspection as unknown as CollectionInspection;
  const [params, setParams] = useSearchParams();
  const step = (STEPS.find((s) => s.value === params.get("step"))?.value ?? "structure") as Step;
  // Step and dataset tab live in the URL, so they survive the reload after a re-check.
  const setStep = (s: Step) =>
    setParams((p) => {
      const next = new URLSearchParams(p);
      if (s === "structure") next.delete("step");
      else next.set("step", s);
      return next;
    }, { replace: true });
  const setActiveKey = (k: string) =>
    setParams((p) => {
      const next = new URLSearchParams(p);
      next.set("ds", k);
      return next;
    }, { replace: true });

  const [plan, setPlan] = useState<CollectionPlan>(() => {
    const p = normalizePlan(imp.collection as CollectionPlan);
    return { ...p, datasets: p.datasets.map((d) => ({ ...d, mapping: d.mapping ?? inspection.datasets[d.key]?.suggested_mapping ?? null })) };
  });
  const [sampling, setSampling] = useState<SamplingSpec>(() => defaultSampling(imp.sampling));
  const [validation, setValidation] = useState<ValidationPolicy>(() => defaultValidation(imp.validation));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const datasets = included(plan);
  const activeKey = params.get("ds");
  const active = datasets.find((d) => d.key === activeKey) ?? datasets[0];
  const info = active ? inspection.datasets[active.key] : undefined;
  const mapping = emptyMapping(active?.mapping);
  const setMapping = (m: MappingSpec) => active && setPlan((p) => updateDataset(p, active.key, { mapping: m }));
  const stale = checkSignature(plan) !== checkSignature(normalizePlan(imp.collection as CollectionPlan));

  const debouncedMapping = useDebounced(mapping, 400);
  const preview = useQuery({
    queryKey: ["imports", imp.id, "preview", active?.key, debouncedMapping],
    queryFn: () => importsApi.preview(imp.id, debouncedMapping, active!.key),
    enabled: !!active && !!info && (step === "mapping" || step === "preview"),
    placeholderData: (prev: PreviewResult | undefined) => prev,
  });
  const debouncedSampling = useDebounced(sampling, 300);
  const estimate = useQuery({
    queryKey: ["imports", imp.id, "estimate", debouncedSampling, checkSignature(imp.collection as CollectionPlan)],
    queryFn: () => importsApi.estimate(imp.id, debouncedSampling),
    enabled: step === "sampling" || step === "create",
    retry: false,
  });

  const totalRows = datasets.reduce((n, d) => n + (inspection.checks[d.key]?.records ?? 0), 0);
  const splits = useMemo(() => [...new Set(datasets.flatMap((d) => d.files.filter((f) => f.include).map((f) => f.split)))].sort(), [datasets]);
  const hasSubsets = datasets.some((d) => d.files.some((f) => f.subset) || d.mapping?.fields?.some((f) => f.target === "subset"));
  const hasCategories = datasets.some((d) => d.mapping?.fields?.some((f) => f.target === "category"));
  const stepIndex = STEPS.findIndex((s) => s.value === step);

  const body = () => ({ collection: plan, sampling, validation });
  const run = async (fn: () => Promise<void>) => {
    setSaving(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e);
    } finally {
      setSaving(false);
    }
  };
  // Saving the plan and re-checking hands the import to a worker; the page shows progress and reloads the wizard.
  const recheck = (then: Step = step) =>
    run(async () => {
      await importsApi.configure(imp.id, body());
      setStep(then);
      const updated = await importsApi.recheck(imp.id, plan);
      qc.setQueryData(queryKeys.importItem(imp.id), updated);
    });
  const go = (next: Step) => {
    const forward = STEPS.findIndex((s) => s.value === next) > stepIndex;
    if (stale && forward) return recheck(next);
    return run(async () => {
      await importsApi.configure(imp.id, body());
      setStep(next);
    });
  };
  const start = () =>
    run(async () => {
      const updated = await importsApi.start(imp.id, body());
      qc.setQueryData(queryKeys.importItem(imp.id), updated);
      void qc.invalidateQueries({ queryKey: ["imports"] });
    });

  if (!options.data) return <Spinner />;
  const datasetTabs = datasets.length > 1 && (
    <Tabs tabs={datasets.map((d) => ({ value: d.key, label: d.name }))} value={active?.key ?? ""} onChange={setActiveKey} />
  );
  const needsRecheck = active && !info;

  return (
    <div className="space-y-5">
      <nav className="grid overflow-hidden rounded-lg border border-line bg-white sm:grid-cols-3 lg:grid-cols-6">
        {STEPS.map((s, i) => (
          <button
            key={s.value}
            onClick={() => (i < stepIndex ? setStep(s.value) : i > stepIndex ? void go(s.value) : undefined)}
            className={clsx(
              "flex items-center gap-3 border-line px-4 py-3.5 text-left transition-colors lg:border-l lg:first:border-l-0",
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

      {step === "structure" && <StructureStep plan={plan} onPlan={setPlan} inspection={inspection} importId={imp.id} stamp={imp.updated_at} />}
      {step === "references" && (
        <ReferencesStep importId={imp.id} active={active?.key ?? ""} onActive={setActiveKey} plan={plan} onPlan={setPlan} inspection={inspection} stale={stale} onRecheck={() => recheck()} rechecking={saving} />
      )}
      {(step === "mapping" || step === "preview") && (
        <div className="space-y-5">
          {datasetTabs}
          {needsRecheck ? (
            <div className="rounded-lg border border-line bg-white p-8 text-center text-sm text-stone-600">
              {active.name} is new. Re-check the archive to profile its fields.
              <div className="mt-3">
                <Button onClick={() => recheck()} loading={saving}>
                  <RefreshCw className="h-4 w-4" /> Re-check
                </Button>
              </div>
            </div>
          ) : step === "mapping" && info ? (
            <MappingStep
              key={active.key}
              mapping={mapping}
              onChange={setMapping}
              inspection={{ schema: info.schema, preview_rows: info.preview_rows, total_rows: info.total_rows, profiled_rows: info.preview_rows.length }}
              notes={info.notes ?? []}
              options={options.data}
              onResetSuggestion={() => info.suggested_mapping && setMapping(emptyMapping(info.suggested_mapping))}
            />
          ) : (
            info && <PreviewStep preview={preview.data} loading={preview.isFetching} error={preview.error} rawRows={info.preview_rows ?? []} />
          )}
        </div>
      )}
      {step === "sampling" && (
        <SamplingStep
          sampling={sampling}
          onChange={setSampling}
          totalRows={totalRows}
          splits={splits}
          estimate={estimate.data}
          hasSubsets={hasSubsets}
          hasCategories={hasCategories}
        />
      )}
      {step === "create" && (
        <CreateStep
          plan={plan}
          onPlan={setPlan}
          inspection={inspection}
          sampling={sampling}
          validation={validation}
          onValidation={setValidation}
          estimate={estimate.data?.selected}
        />
      )}

      {!!error && <ErrorDetails error={error} />}

      <div className="sticky bottom-4 z-10 flex items-center justify-between gap-3 rounded-lg border border-line bg-white/95 px-4 py-3 shadow-[0_4px_16px_rgba(28,25,23,0.06)] backdrop-blur">
        <Button variant="secondary" onClick={() => setStep(STEPS[stepIndex - 1].value)} disabled={stepIndex === 0}>
          <ArrowLeft className="h-4 w-4" /> Back
        </Button>
        <div className="flex items-center gap-3">
          <span className="hidden text-xs text-stone-500 sm:inline">
            {datasets.length} dataset{datasets.length === 1 ? "" : "s"}
            {(() => {
              const n = datasets.reduce((s, d) => s + countProblems(inspection.checks[d.key]?.by_status ?? {}), 0);
              return n ? <span className="text-amber-700"> · {n} unresolved reference{n === 1 ? "" : "s"}</span> : " · all references resolved";
            })()}
            {stale && <span className="text-brand-700"> · changes not re-checked</span>}
          </span>
          {step === "create" ? (
            <Button onClick={start} loading={saving} disabled={!datasets.length}>
              Create {datasets.length > 1 ? `${datasets.length} datasets` : "dataset"} <ArrowRight className="h-4 w-4" />
            </Button>
          ) : (
            <Button onClick={() => go(STEPS[stepIndex + 1].value)} loading={saving} disabled={!datasets.length}>
              {stale ? "Re-check & continue" : "Continue"} <ArrowRight className="h-4 w-4" />
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
