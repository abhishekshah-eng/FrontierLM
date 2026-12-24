import type { CollectionDatasetPlan, CollectionPlan, MappingSpec } from "@/lib/api/types";

/** Plan helpers for the collection wizard. Everything here is pure, so edits stay undoable by state. */

export const emptyMapping = (m: Partial<MappingSpec> | null | undefined): MappingSpec => ({
  task_type: m?.task_type ?? "short_answer",
  fields: m?.fields ?? [],
  assets: m?.assets ?? [],
  unmapped: m?.unmapped ?? "metadata",
  default_split: m?.default_split ?? "test",
});

export const normalizePlan = (p: Partial<CollectionPlan> | null | undefined): CollectionPlan => ({
  name: p?.name ?? "",
  slug: p?.slug ?? null,
  datasets: (p?.datasets ?? []).map((d) => ({ ...d, manual: d.manual ?? {}, asset_fields: d.asset_fields ?? [], description: d.description ?? "" })),
  resolver: { aliases: [], auto_prefix: true, case_sensitive: true, allow_filename: false, ...p?.resolver },
  include_unreferenced: p?.include_unreferenced ?? true,
});

/** The parts of the plan the reference check depends on; when they change the check must re-run. */
export const checkSignature = (p: Partial<CollectionPlan> | null | undefined) =>
  JSON.stringify({
    d: (p?.datasets ?? []).map((d) => [d.key, d.root, d.asset_fields, d.manual ?? {}, d.files.map((f) => [f.path, f.include])]),
    r: p?.resolver ?? null,
  });

export const relTo = (path: string, root: string) => (root && path.startsWith(`${root}/`) ? path.slice(root.length + 1) : path);
export const dirOf = (path: string) => (path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "");
export const updateDataset = (plan: CollectionPlan, key: string, patch: Partial<CollectionDatasetPlan>): CollectionPlan => ({
  ...plan,
  datasets: plan.datasets.map((d) => (d.key === key ? { ...d, ...patch } : d)),
});

/** Datasets that get records (and so a field mapping): included, with an included JSONL file. */
export const included = (plan: CollectionPlan) => plan.datasets.filter((d) => d.include && d.files.some((f) => f.include));
