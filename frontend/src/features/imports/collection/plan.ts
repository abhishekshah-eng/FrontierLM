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
const stem = (path: string) => path.split("/").pop()!.replace(/\.(jsonl|ndjson|json)(\.gz)?$/i, "");

const uniqueKey = (base: string, taken: Set<string>) => {
  const clean = base.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "dataset";
  let key = clean;
  for (let i = 2; taken.has(key); i++) key = `${clean}-${i}`;
  return key;
};

export const NEW_DATASET = "__new__";

/** Move one JSONL file to another dataset (or a new one). Datasets left without files are dropped. */
export function moveFile(plan: CollectionPlan, path: string, toKey: string): CollectionPlan {
  const from = plan.datasets.find((d) => d.files.some((f) => f.path === path));
  if (!from || from.key === toKey) return plan;
  const file = from.files.find((f) => f.path === path)!;
  let datasets = plan.datasets.map((d) => (d === from ? { ...d, files: d.files.filter((f) => f.path !== path) } : d));
  if (toKey === NEW_DATASET) {
    const key = uniqueKey(stem(path), new Set(datasets.map((d) => d.key)));
    const created: CollectionDatasetPlan = {
      key,
      name: stem(path).replace(/[_-]+/g, " ").replace(/^\w/, (c) => c.toUpperCase()),
      root: from.root,
      include: true,
      files: [{ ...file, split: file.split || "test" }],
      asset_fields: from.asset_fields,
      manual: {},
      mapping: null,
      slug: null,
      description: "",
    };
    datasets = [...datasets, created];
  } else {
    datasets = datasets.map((d) => (d.key === toKey ? { ...d, files: [...d.files, file] } : d));
  }
  return { ...plan, datasets: datasets.filter((d) => d.files.length > 0) };
}

export const updateDataset = (plan: CollectionPlan, key: string, patch: Partial<CollectionDatasetPlan>): CollectionPlan => ({
  ...plan,
  datasets: plan.datasets.map((d) => (d.key === key ? { ...d, ...patch } : d)),
});

export const included = (plan: CollectionPlan) => plan.datasets.filter((d) => d.include && d.files.some((f) => f.include));
