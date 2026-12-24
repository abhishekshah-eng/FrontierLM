import { inputClass } from "@/components/ui/Field";
import { Badge } from "@/components/ui/Badge";
import type { CollectionInspection, CollectionPlan, SamplingSpec, ValidationPolicy } from "@/lib/api/types";
import { fmtInt } from "@/lib/format";

import { taskLabel } from "../../datasets/taskTypes";
import { DEFAULT_SEED } from "../SamplingStep";
import { slugify, ValidationCard } from "../TargetStep";
import { countProblems } from "./matchStatus";
import { included, updateDataset } from "./plan";

export const datasetSlugFor = (plan: CollectionPlan, key: string) => {
  const col = plan.slug || slugify(plan.name) || "collection";
  const d = plan.datasets.find((x) => x.key === key);
  return d?.is_root || key === col ? col : `${col}-${slugify(key)}`;
};

/** Worst share of rows that will fail because a reference did not resolve (they are invalid at import). */
export const worstProblemPercent = (plan: CollectionPlan, inspection: CollectionInspection) => {
  const shares = included(plan).map((d) => {
    const c = inspection.checks[d.key];
    return c?.records ? (c.rows_with_problems / c.records) * 100 : 0;
  });
  return shares.length ? Math.max(...shares) : null;
};

/** Last step: names, slugs and the import rules. Each child dataset gets its own immutable version. */
export function CreateStep({
  plan,
  onPlan,
  inspection,
  sampling,
  validation,
  onValidation,
  estimate,
}: {
  plan: CollectionPlan;
  onPlan: (p: CollectionPlan) => void;
  inspection: CollectionInspection;
  sampling: SamplingSpec;
  validation: ValidationPolicy;
  onValidation: (v: ValidationPolicy) => void;
  estimate: number | null | undefined;
}) {
  const datasets = included(plan);
  const emptyRoot = plan.datasets.find((d) => d.is_root && !datasets.includes(d));
  const t = inspection.totals;
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="space-y-5">
        <div className="rounded-lg border border-line bg-white p-5">
          <h2 className="mb-4 text-base font-semibold tracking-tight">Collection</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium text-stone-800">Name</span>
              <input className={`${inputClass} w-full`} value={plan.name} onChange={(e) => onPlan({ ...plan, name: e.target.value })} />
            </label>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium text-stone-800">Slug</span>
              <input
                className={`${inputClass} w-full font-mono`}
                placeholder={slugify(plan.name)}
                value={plan.slug ?? ""}
                onChange={(e) => onPlan({ ...plan, slug: slugify(e.target.value) || null })}
              />
              <span className="mt-1 block text-xs text-stone-500">A number is added if it is taken.</span>
            </label>
          </div>
          <label className="mt-4 flex cursor-pointer items-start gap-3">
            <input type="checkbox" className="mt-0.5 h-4 w-4" checked={plan.include_unreferenced} onChange={(e) => onPlan({ ...plan, include_unreferenced: e.target.checked })} />
            <span>
              <span className="block text-sm font-medium text-stone-800">Keep unreferenced files</span>
              <span className="block text-xs text-stone-500">
                Upload the {fmtInt(t.unreferenced_assets)} asset(s) no record points to, so the archive can be browsed and exported whole.
              </span>
            </span>
          </label>
        </div>

        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <div className="border-b border-line px-5 py-4">
            <h2 className="text-base font-semibold tracking-tight">Datasets to create</h2>
            <p className="mt-0.5 text-xs text-stone-500">Each becomes its own dataset with an immutable v1, linked to the collection.</p>
            {emptyRoot && (
              <p className="mt-1 text-xs text-stone-500">
                Plus the root dataset <span className="font-medium text-stone-700">{emptyRoot.name}</span> (
                <span className="font-mono">{datasetSlugFor(plan, emptyRoot.key)}</span>): no records, it holds the files around the nested datasets.
              </p>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th className="rownum">#</th>
                  <th>Dataset</th>
                  <th>Slug</th>
                  <th>Task</th>
                  <th>Splits</th>
                  <th className="text-right">Rows</th>
                  <th className="text-right">Unresolved</th>
                </tr>
              </thead>
              <tbody>
                {datasets.map((d, i) => {
                  const c = inspection.checks[d.key];
                  const problems = c ? countProblems(c.by_status) : 0;
                  return (
                    <tr key={d.key}>
                      <td className="rownum">{i + 1}</td>
                      <td className="font-medium text-stone-900">{d.name}</td>
                      <td>
                        <input
                          className={`${inputClass} h-8 w-56 font-mono text-xs`}
                          placeholder={datasetSlugFor(plan, d.key)}
                          value={d.slug ?? ""}
                          onChange={(e) => onPlan(updateDataset(plan, d.key, { slug: slugify(e.target.value) || null }))}
                        />
                      </td>
                      <td>
                        <Badge tone="brand">{taskLabel(d.mapping?.task_type)}</Badge>
                      </td>
                      <td className="text-xs text-stone-600">{[...new Set(d.files.filter((f) => f.include).map((f) => f.split))].join(" · ")}</td>
                      <td className="text-right tabular-nums">{fmtInt(c?.records)}</td>
                      <td className={problems ? "text-right tabular-nums text-rose-700" : "text-right tabular-nums text-stone-500"}>{fmtInt(problems)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <ValidationCard validation={validation} onValidation={onValidation} previewInvalidPercent={worstProblemPercent(plan, inspection)}
          invalidLabel="of a dataset's rows have an unresolved asset reference"
        />
      </div>

      <div className="rounded-lg border border-line bg-white">
        <div className="border-b border-line px-5 py-4">
          <h2 className="text-base font-semibold tracking-tight">Summary</h2>
        </div>
        <dl className="divide-y divide-line px-5 text-sm">
          {(
            [
              ["Datasets", datasets.length],
              ["Rows", fmtInt(estimate ?? datasets.reduce((n, d) => n + (inspection.checks[d.key]?.records ?? 0), 0))],
              ["Files uploaded", fmtInt(plan.include_unreferenced ? t.assets : t.referenced)],
              ["Import", sampling.enabled ? `${sampling.size_mode === "percent" ? `${sampling.size}%` : fmtInt(sampling.size)} per dataset, ${sampling.method}` : "Entire datasets"],
              ...(sampling.enabled && sampling.method === "deterministic" ? [["Seed", <span className="font-mono">{sampling.seed ?? DEFAULT_SEED}</span>]] : []),
              ["Asset references", "Rewritten to asset://sha256/… (original JSONL kept)"],
            ] as [string, React.ReactNode][]
          ).map(([k, v]) => (
            <div key={k} className="flex justify-between gap-4 py-2">
              <dt className="text-stone-500">{k}</dt>
              <dd className="text-right text-stone-900">{v}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}
