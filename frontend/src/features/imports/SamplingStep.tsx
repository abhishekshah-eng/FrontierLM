import clsx from "clsx";
import { Dices, Lock, Shuffle } from "lucide-react";

import { inputClass } from "@/components/ui/Field";
import { Tabs } from "@/components/ui/Tabs";
import { Toggle } from "@/components/ui/Toggle";
import type { SamplingSpec } from "@/lib/api/types";
import { fmtInt } from "@/lib/format";

export const DEFAULT_SEED = 42;

export const defaultSampling = (s: Partial<SamplingSpec> | undefined): SamplingSpec => ({
  enabled: s?.enabled ?? false,
  size_mode: s?.size_mode ?? "count",
  size: s?.size ?? 1000,
  method: s?.method ?? "deterministic",
  seed: s?.seed ?? null,
  stratify_by: s?.stratify_by ?? [],
  splits: s?.splits ?? null,
});

function Choice({ active, onClick, icon, title, children }: { active: boolean; onClick: () => void; icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={clsx(
        "flex-1 rounded-md border px-4 py-3 text-left transition-colors",
        active ? "border-brand-600 bg-brand-50/60 ring-1 ring-brand-600" : "border-line hover:border-stone-400",
      )}
    >
      <div className="flex items-center gap-2 text-sm font-medium text-stone-900">
        {icon} {title}
      </div>
      <div className="mt-1 text-xs leading-relaxed text-stone-600">{children}</div>
    </button>
  );
}

export function SamplingStep({
  sampling,
  onChange,
  totalRows,
  splits,
  estimate,
  hasSubsets,
  hasCategories,
}: {
  sampling: SamplingSpec;
  onChange: (s: SamplingSpec) => void;
  totalRows: number | null | undefined;
  splits: string[];
  estimate: { population: number | null; selected: number | null } | undefined;
  hasSubsets: boolean;
  hasCategories: boolean;
}) {
  const set = (patch: Partial<SamplingSpec>) => onChange({ ...sampling, ...patch });
  const selectedSplits = sampling.splits ?? splits;
  const toggleStrat = (k: "split" | "category" | "subset") =>
    set({ stratify_by: sampling.stratify_by.includes(k) ? sampling.stratify_by.filter((x) => x !== k) : [...sampling.stratify_by, k] });

  return (
    <div className="space-y-5">
      <div className="rounded-lg border border-line bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold tracking-tight">Create a sample?</h2>
            <p className="mt-1 max-w-2xl text-sm text-stone-600">
              Off: the entire dataset{totalRows ? ` (${fmtInt(totalRows)} rows)` : ""} is imported. On: only a subset is kept — useful for quick, cheap benchmark runs. The
              original upload is always stored, so you can create other samples later.
            </p>
          </div>
          <Toggle checked={sampling.enabled} onChange={(enabled) => set({ enabled })} label={sampling.enabled ? "Sampling on" : "Import everything"} />
        </div>
      </div>

      {splits.length > 1 && (
        <div className="rounded-lg border border-line bg-white p-5">
          <h3 className="text-sm font-medium text-stone-900">Splits to include</h3>
          <div className="mt-3 flex flex-wrap gap-4">
            {splits.map((s) => (
              <label key={s} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="h-4 w-4 accent-brand-700"
                  checked={selectedSplits.includes(s)}
                  onChange={() => {
                    const next = selectedSplits.includes(s) ? selectedSplits.filter((x) => x !== s) : [...selectedSplits, s];
                    set({ splits: next.length === splits.length || !next.length ? null : next });
                  }}
                />
                {s}
              </label>
            ))}
          </div>
        </div>
      )}

      {sampling.enabled && (
        <div className="space-y-5 rounded-lg border border-line bg-white p-5">
          <div className="grid gap-5 md:grid-cols-[auto_1fr]">
            <div>
              <h3 className="mb-2 text-sm font-medium text-stone-900">Sample size</h3>
              <div className="flex items-center gap-2">
                <input
                  type="number"
                  min={sampling.size_mode === "percent" ? 0.1 : 1}
                  max={sampling.size_mode === "percent" ? 100 : undefined}
                  step={sampling.size_mode === "percent" ? 0.1 : 1}
                  className={clsx(inputClass, "w-32 tabular-nums")}
                  value={sampling.size}
                  onChange={(e) => set({ size: Number(e.target.value) })}
                />
                <Tabs<"count" | "percent">
                  tabs={[
                    { value: "count", label: "rows" },
                    { value: "percent", label: "%" },
                  ]}
                  value={sampling.size_mode}
                  onChange={(size_mode) => set({ size_mode, size: size_mode === "percent" ? Math.min(sampling.size, 10) : Math.max(1, Math.round(sampling.size)) })}
                />
              </div>
              <p className="mt-2 text-xs text-stone-500">
                {estimate?.selected != null ? (
                  <>
                    ≈ <span className="font-semibold text-stone-900">{fmtInt(estimate.selected)}</span> of {fmtInt(estimate.population)} rows
                  </>
                ) : (
                  "Final count is known after validation."
                )}
              </p>
            </div>
            <div>
              <h3 className="mb-2 text-sm font-medium text-stone-900">Method</h3>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Choice active={sampling.method === "deterministic"} onClick={() => set({ method: "deterministic" })} icon={<Lock className="h-4 w-4 text-brand-700" />} title="Deterministic">
                  Same file + same settings → exactly the same rows, every time. Each row is ranked by a hash of its ID and the seed.
                </Choice>
                <Choice active={sampling.method === "random"} onClick={() => set({ method: "random", seed: null })} icon={<Shuffle className="h-4 w-4 text-brand-700" />} title="Random">
                  A fresh random sample on each import. The seed that was drawn is saved, so any result can still be reproduced.
                </Choice>
              </div>
            </div>
          </div>

          {sampling.method === "deterministic" && (
            <div className="flex flex-wrap items-center gap-3 border-t border-line pt-5">
              <Dices className="h-4 w-4 text-stone-500" />
              <label className="flex items-center gap-2 text-sm text-stone-700">
                Seed
                <input
                  type="number"
                  min={0}
                  className={clsx(inputClass, "h-9 w-32 font-mono")}
                  value={sampling.seed ?? DEFAULT_SEED}
                  onChange={(e) => set({ seed: e.target.value === "" ? null : Number(e.target.value) })}
                />
              </label>
              <span className="text-xs text-stone-500">Default {DEFAULT_SEED}. Change it to get a different — but equally reproducible — sample.</span>
            </div>
          )}

          <div className="border-t border-line pt-5">
            <h3 className="text-sm font-medium text-stone-900">Stratify</h3>
            <p className="mt-0.5 text-xs text-stone-500">Keep the same proportions as the full dataset for these fields.</p>
            <div className="mt-3 flex flex-wrap gap-4">
              {(
                [
                  ["split", "Split", splits.length > 1],
                  ["subset", "Subset / subject", hasSubsets],
                  ["category", "Category", hasCategories],
                ] as const
              ).map(([k, label, available]) => (
                <label key={k} className={clsx("flex items-center gap-2 text-sm", !available && "opacity-50")}>
                  <input type="checkbox" className="h-4 w-4 accent-brand-700" disabled={!available} checked={sampling.stratify_by.includes(k)} onChange={() => toggleStrat(k)} />
                  {label}
                </label>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
