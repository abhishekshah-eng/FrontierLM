import clsx from "clsx";

import { Field, inputClass } from "@/components/ui/Field";
import { Tabs } from "@/components/ui/Tabs";
import type { Dataset, DatasetTarget, MappingSpec, SamplingSpec, ValidationPolicy } from "@/lib/api/types";
import { fmtInt } from "@/lib/format";

import { taskLabel } from "../datasets/taskTypes";
import { DEFAULT_SEED } from "./SamplingStep";

export const slugify = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-2 text-sm">
      <dt className="text-stone-500">{label}</dt>
      <dd className="text-right text-stone-900">{children}</dd>
    </div>
  );
}

export function TargetStep({
  target,
  onTarget,
  validation,
  onValidation,
  datasets,
  mapping,
  sampling,
  totalRows,
  previewPassRate,
  previewInvalidPercent,
}: {
  target: DatasetTarget;
  onTarget: (t: DatasetTarget) => void;
  validation: ValidationPolicy;
  onValidation: (v: ValidationPolicy) => void;
  datasets: Dataset[];
  mapping: MappingSpec;
  sampling: SamplingSpec;
  totalRows: number | null | undefined;
  previewPassRate: number | null;
  previewInvalidPercent: number | null;
}) {
  const mode = target.existing_slug ? "existing" : "new";
  const custom = datasets.filter((d) => d.loader === "custom");
  const slugTaken = !target.existing_slug && !!target.slug && datasets.some((d) => d.slug === target.slug);

  return (
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="space-y-5">
        <div className="rounded-lg border border-line bg-white p-5">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold tracking-tight">Destination</h2>
            <Tabs<"new" | "existing">
              tabs={[
                { value: "new", label: "New dataset" },
                { value: "existing", label: "New version of…" },
              ]}
              value={mode}
              onChange={(m) => onTarget(m === "new" ? { name: target.name, description: target.description } : { existing_slug: custom[0]?.slug ?? "" })}
            />
          </div>
          {mode === "new" ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Dataset name">
                <input className={`${inputClass} w-full`} value={target.name ?? ""} onChange={(e) => onTarget({ ...target, name: e.target.value })} maxLength={200} />
              </Field>
              <Field
                label="ID"
                hint={slugTaken ? <span className="text-rose-700">Already taken — choose another.</span> : "Used in URLs and the API. Leave empty to derive it from the name."}
              >
                <input
                  className={clsx(inputClass, "w-full font-mono", slugTaken && "border-rose-400")}
                  placeholder={slugify(target.name ?? "") || "my-dataset"}
                  value={target.slug ?? ""}
                  onChange={(e) => onTarget({ ...target, slug: slugify(e.target.value) || null })}
                />
              </Field>
              <div className="sm:col-span-2">
                <Field label="Description">
                  <textarea
                    className={`${inputClass} h-20 w-full py-2`}
                    value={target.description ?? ""}
                    onChange={(e) => onTarget({ ...target, description: e.target.value })}
                    placeholder="What is in this dataset, where it came from, license…"
                  />
                </Field>
              </div>
            </div>
          ) : (
            <Field label="Dataset" hint="The import becomes the next version. Identical content reuses the existing version.">
              <select className={`${inputClass} w-full`} value={target.existing_slug ?? ""} onChange={(e) => onTarget({ existing_slug: e.target.value })}>
                {custom.map((d) => (
                  <option key={d.slug} value={d.slug}>
                    {d.name} ({d.slug}) · {d.versions.length} version(s)
                  </option>
                ))}
              </select>
            </Field>
          )}
        </div>

        <ValidationCard validation={validation} onValidation={onValidation} previewInvalidPercent={previewInvalidPercent} />
      </div>

      <div className="rounded-lg border border-line bg-white">
        <div className="border-b border-line px-5 py-4">
          <h2 className="text-base font-semibold tracking-tight">Summary</h2>
        </div>
        <dl className="divide-y divide-line px-5">
          <Row label="Task">{taskLabel(mapping.task_type)}</Row>
          <Row label="Mapped fields">{mapping.fields.length + mapping.assets.length}</Row>
          <Row label="Source rows">{fmtInt(totalRows)}</Row>
          {previewPassRate !== null && <Row label="Preview pass rate">{previewPassRate.toFixed(0)}%</Row>}
          <Row label="Import">
            {sampling.enabled ? `${sampling.size_mode === "percent" ? `${sampling.size}%` : fmtInt(sampling.size)} rows, ${sampling.method}` : "Entire dataset"}
          </Row>
          {sampling.enabled && sampling.method === "deterministic" && (
            <Row label="Seed">
              <span className="font-mono">{sampling.seed ?? DEFAULT_SEED}</span>
            </Row>
          )}
          {sampling.enabled && sampling.stratify_by.length > 0 && <Row label="Stratified by">{sampling.stratify_by.join(", ")}</Row>}
          {sampling.splits && <Row label="Splits">{sampling.splits.join(", ")}</Row>}
          <Row label="Destination">{target.existing_slug ? `${target.existing_slug} (new version)` : target.name || "—"}</Row>
        </dl>
      </div>
    </div>
  );
}

/** Invalid-row and duplicate policy, shared by the single-file and collection wizards. */
export function ValidationCard({
  validation,
  onValidation,
  previewInvalidPercent,
  invalidLabel = "of preview rows are invalid",
}: {
  validation: ValidationPolicy;
  onValidation: (v: ValidationPolicy) => void;
  previewInvalidPercent: number | null;
  /** What the percentage measures, e.g. rows with unresolved asset references. */
  invalidLabel?: string;
}) {
  return (
    <div className="rounded-lg border border-line bg-white p-5">
      <h2 className="mb-4 text-base font-semibold tracking-tight">Validation</h2>
      <div className="grid gap-5 sm:grid-cols-3">
        <Field label="Invalid rows">
          <select className={`${inputClass} w-full`} value={validation.on_invalid} onChange={(e) => onValidation({ ...validation, on_invalid: e.target.value as ValidationPolicy["on_invalid"] })}>
            <option value="skip">Skip and report</option>
            <option value="fail">Fail the import</option>
          </select>
        </Field>
        <Field label="Fail above" hint="Share of invalid rows that aborts the import.">
          <div className="flex items-center gap-2">
            <input
              type="number"
              min={0}
              max={100}
              className={`${inputClass} w-24 tabular-nums`}
              value={validation.max_invalid_percent}
              disabled={validation.on_invalid === "fail"}
              onChange={(e) => onValidation({ ...validation, max_invalid_percent: Number(e.target.value) })}
            />
            <span className="text-sm text-stone-500">%</span>
          </div>
        </Field>
        <Field label="Duplicate content">
          <select className={`${inputClass} w-full`} value={validation.dedupe} onChange={(e) => onValidation({ ...validation, dedupe: e.target.value as ValidationPolicy["dedupe"] })}>
            <option value="skip_duplicates">Skip duplicates</option>
            <option value="keep">Keep duplicates</option>
            <option value="fail">Fail the import</option>
          </select>
        </Field>
      </div>
      <p className="mt-3 text-xs text-stone-500">Duplicate IDs are always rejected, because every sample needs a unique ID.</p>
      {previewInvalidPercent !== null && previewInvalidPercent > 0 && (validation.on_invalid === "fail" || previewInvalidPercent > validation.max_invalid_percent) && (
        <p className="mt-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          {previewInvalidPercent.toFixed(0)}% {invalidLabel} —{" "}
          {validation.on_invalid === "fail"
            ? "with “Fail the import” the import will stop at the first invalid row."
            : `above the ${validation.max_invalid_percent}% limit, so the import will likely fail. Fix the mapping or references, or raise the limit.`}
        </p>
      )}
    </div>
  );
}
