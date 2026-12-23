import clsx from "clsx";
import { AlertCircle, Plus, Trash2, Wand2, X } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { inputClass } from "@/components/ui/Field";
import { TableToolbar } from "@/components/ui/TableToolbar";
import { Toggle } from "@/components/ui/Toggle";
import type { AssetMapping, FieldMapping, FieldSource, ImportOptions, Inspection, MappingSpec, SchemaField, TransformStep } from "@/lib/api/types";
import { fmtInt, matchesQuery } from "@/lib/format";

const ROLE_TONE: Record<string, "brand" | "green" | "amber" | "violet" | "sky" | "neutral"> = {
  id: "neutral",
  question: "brand",
  text: "brand",
  choices: "violet",
  choice_column: "violet",
  answer: "green",
  split: "amber",
  subset: "sky",
  category: "sky",
  asset: "amber",
};

const TRANSFORM_ARGS: Record<string, { key: string; placeholder: string }[]> = {
  index_to_letter: [{ key: "base", placeholder: "0" }],
  letter_to_index: [{ key: "base", placeholder: "0" }],
  split: [{ key: "separator", placeholder: "," }],
  join: [{ key: "separator", placeholder: " " }],
  regex_extract: [
    { key: "pattern", placeholder: "####\\s*(.+)" },
    { key: "group", placeholder: "1" },
  ],
  replace: [
    { key: "old", placeholder: "find" },
    { key: "new", placeholder: "replace" },
  ],
  prefix: [{ key: "value", placeholder: "text" }],
  map_values: [{ key: "mapping", placeholder: '{"0":"neg","1":"pos"}' }],
};

const fmtExample = (v: unknown) => {
  if (v && typeof v === "object" && "__binary__" in (v as object)) return `‹${(v as { mime?: string }).mime ?? "binary"}›`;
  const s = typeof v === "string" ? v : JSON.stringify(v);
  return s.length > 60 ? `${s.slice(0, 60)}…` : s;
};

function SchemaPanel({ inspection }: { inspection: Partial<Inspection> }) {
  const [q, setQ] = useState("");
  const fields = (inspection.schema ?? []).filter((f) => matchesQuery(q, f.path, f.role, f.type));
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-white">
      <div className="border-b border-line px-5 py-4">
        <h2 className="text-base font-semibold tracking-tight">Detected schema</h2>
        <p className="mt-0.5 text-xs text-stone-500">
          {fmtInt(inspection.schema?.length)} fields from {fmtInt(inspection.profiled_rows)} profiled rows
          {inspection.total_rows ? ` of ${fmtInt(inspection.total_rows)}` : ""}
        </p>
      </div>
      <TableToolbar q={q} onQ={setQ} placeholder="Search fields" />
      <div className="max-h-[38rem] overflow-y-auto">
        <table className="table-base">
          <thead>
            <tr>
              <th>Field</th>
              <th>Type</th>
              <th className="text-right">Nulls</th>
            </tr>
          </thead>
          <tbody>
            {fields.map((f: SchemaField) => (
              <tr key={f.path}>
                <td className="whitespace-normal">
                  <div className="flex flex-wrap items-center gap-1.5" style={{ paddingLeft: f.depth * 12 }}>
                    <span className="font-mono text-xs text-stone-900">{f.path}</span>
                    {f.role && <Badge tone={ROLE_TONE[f.role] ?? "neutral"}>{f.role.replace("_", " ")}</Badge>}
                  </div>
                  <div className="mt-0.5 truncate text-xs text-stone-500" style={{ paddingLeft: f.depth * 12 }} title={f.examples.map(fmtExample).join(" · ")}>
                    {f.examples.slice(0, 2).map(fmtExample).join(" · ")}
                  </div>
                </td>
                <td className="text-xs text-stone-600">
                  {f.type}
                  {f.item_type ? `<${f.item_type}>` : ""}
                </td>
                <td className="text-right text-xs tabular-nums text-stone-500">{f.null_percent ? `${f.null_percent.toFixed(0)}%` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SourceEditor({ source, paths, onChange }: { source: FieldSource; paths: string[]; onChange: (s: FieldSource) => void }) {
  return (
    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
      <select
        className={clsx(inputClass, "h-9 w-28")}
        value={source.kind}
        onChange={(e) => {
          const kind = e.target.value as FieldSource["kind"];
          onChange(
            kind === "path"
              ? { kind, path: paths[0] }
              : kind === "combine"
                ? { kind, paths: [] }
                : kind === "template"
                  ? { kind, template: "" }
                  : { kind, value: "" },
          );
        }}
      >
        <option value="path">Field</option>
        <option value="combine">Combine</option>
        <option value="template">Template</option>
        <option value="constant">Constant</option>
      </select>
      {source.kind === "path" && (
        <input
          list="schema-paths"
          className={clsx(inputClass, "h-9 min-w-[10rem] flex-1 font-mono text-xs")}
          value={source.path ?? ""}
          onChange={(e) => onChange({ ...source, path: e.target.value })}
          placeholder="field.path"
        />
      )}
      {source.kind === "combine" && (
        <div className="flex min-w-[10rem] flex-1 flex-wrap items-center gap-1">
          {(source.paths ?? []).map((p, i) => (
            <span key={i} className="inline-flex items-center gap-1 rounded border border-line bg-stone-50 px-1.5 py-0.5 font-mono text-xs">
              {p}
              <button onClick={() => onChange({ ...source, paths: source.paths!.filter((_, j) => j !== i) })} aria-label="Remove">
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
          <select className={clsx(inputClass, "h-8 w-32 text-xs")} value="" onChange={(e) => e.target.value && onChange({ ...source, paths: [...(source.paths ?? []), e.target.value] })}>
            <option value="">+ add field</option>
            {paths.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </div>
      )}
      {source.kind === "template" && (
        <input
          className={clsx(inputClass, "h-9 min-w-[12rem] flex-1 font-mono text-xs")}
          value={source.template ?? ""}
          onChange={(e) => onChange({ ...source, template: e.target.value })}
          placeholder="{title}: {body}"
        />
      )}
      {source.kind === "constant" && (
        <input
          className={clsx(inputClass, "h-9 min-w-[10rem] flex-1 text-xs")}
          value={String(source.value ?? "")}
          onChange={(e) => onChange({ ...source, value: e.target.value })}
          placeholder="value"
        />
      )}
    </div>
  );
}

function TransformsEditor({ steps, options, onChange }: { steps: TransformStep[]; options: ImportOptions["transforms"]; onChange: (t: TransformStep[]) => void }) {
  const setArg = (i: number, key: string, raw: string) => {
    let value: unknown = raw;
    if (key === "base" || key === "group") value = raw === "" ? undefined : Number(raw);
    if (key === "mapping") {
      try {
        value = JSON.parse(raw);
      } catch {
        value = raw;
      }
    }
    onChange(steps.map((s, j) => (j === i ? { ...s, args: { ...(s.args ?? {}), [key]: value } } : s)));
  };
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {steps.map((s, i) => (
        <span key={i} className="inline-flex items-center gap-1 rounded border border-brand-200 bg-brand-50 px-1.5 py-0.5 text-xs text-brand-800">
          <span className="font-mono">{s.op}</span>
          {(TRANSFORM_ARGS[s.op] ?? []).map((a) => (
            <input
              key={a.key}
              title={a.key}
              className="h-5 w-20 rounded-sm border border-brand-200 bg-white px-1 font-mono text-[11px] text-stone-800 outline-none"
              placeholder={a.placeholder}
              value={typeof s.args?.[a.key] === "object" ? JSON.stringify(s.args?.[a.key]) : String(s.args?.[a.key] ?? "")}
              onChange={(e) => setArg(i, a.key, e.target.value)}
            />
          ))}
          <button onClick={() => onChange(steps.filter((_, j) => j !== i))} aria-label="Remove transform">
            <X className="h-3 w-3" />
          </button>
        </span>
      ))}
      <select
        className="h-7 rounded border border-dashed border-stone-300 bg-white px-1.5 text-xs text-stone-600 hover:border-stone-400"
        value=""
        onChange={(e) => e.target.value && onChange([...steps, { op: e.target.value, args: {} }])}
        title="Add a transform"
      >
        <option value="">+ transform</option>
        {options.map((t) => (
          <option key={t.op} value={t.op} title={t.description}>
            {t.op} — {t.description}
          </option>
        ))}
      </select>
    </div>
  );
}

const STRUCTURAL = ["external_id", "split", "subset", "category"];

export function MappingStep({
  mapping,
  onChange,
  inspection,
  notes,
  options,
  onResetSuggestion,
}: {
  mapping: MappingSpec;
  onChange: (m: MappingSpec) => void;
  inspection: Partial<Inspection>;
  notes: string[];
  options: ImportOptions;
  onResetSuggestion: () => void;
}) {
  const paths = useMemo(() => (inspection.schema ?? []).map((f) => f.path), [inspection.schema]);
  const task = options.task_types.find((t) => t.value === mapping.task_type);
  const required = [...(task?.required_input ?? []).map((k) => `input.${k}`), ...(task?.required_reference ?? []).map((k) => `reference.${k}`)];
  const targets = new Set(mapping.fields.map((f) => f.target));
  const missing = required.filter((r) => !targets.has(r));
  const [newTarget, setNewTarget] = useState("");

  const setField = (i: number, f: FieldMapping) => onChange({ ...mapping, fields: mapping.fields.map((x, j) => (j === i ? f : x)) });
  const addField = (target: string) => {
    if (!target || targets.has(target)) return;
    onChange({ ...mapping, fields: [...mapping.fields, { target, source: { kind: "path", path: paths[0] ?? "" }, transforms: [] }] });
    setNewTarget("");
  };
  const suggestions = [
    ...required,
    ...STRUCTURAL,
    "input.context",
    "input.instruction",
    "input.labels",
    "reference.aliases",
    "reference.explanation",
    ...paths.map((p) => `metadata.${p.split(".").pop()}`),
  ].filter((t, i, a) => !targets.has(t) && a.indexOf(t) === i);

  const setAsset = (i: number, a: AssetMapping) => onChange({ ...mapping, assets: mapping.assets.map((x, j) => (j === i ? a : x)) });

  return (
    <div className="grid items-start gap-5 xl:grid-cols-[22rem_minmax(0,1fr)]">
      <SchemaPanel inspection={inspection} />

      <div className="space-y-5">
        <div className="rounded-lg border border-line bg-white p-5">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-base font-semibold tracking-tight">Task type</h2>
            <Button variant="ghost" size="sm" onClick={onResetSuggestion}>
              <Wand2 className="h-3.5 w-3.5" /> Use suggested mapping
            </Button>
          </div>
          <div className="grid gap-2 sm:grid-cols-3">
            {options.task_types.map((t) => (
              <button
                key={t.value}
                type="button"
                onClick={() => onChange({ ...mapping, task_type: t.value })}
                className={clsx(
                  "rounded-md border px-3 py-2.5 text-left transition-colors",
                  mapping.task_type === t.value ? "border-brand-600 bg-brand-50/60 ring-1 ring-brand-600" : "border-line hover:border-stone-400",
                )}
              >
                <div className="text-sm font-medium text-stone-900">{t.label}</div>
                <div className="mt-0.5 line-clamp-2 text-xs text-stone-500">{t.description}</div>
              </button>
            ))}
          </div>
          {notes.length > 0 && (
            <ul className="mt-4 space-y-1 rounded-md bg-stone-50 px-4 py-3 text-xs text-stone-600">
              {notes.map((n) => (
                <li key={n} className="flex gap-2">
                  <Wand2 className="mt-0.5 h-3 w-3 shrink-0 text-brand-600" /> {n}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
            <div>
              <h2 className="text-base font-semibold tracking-tight">Field mapping</h2>
              <p className="mt-0.5 text-xs text-stone-500">
                Map source fields to canonical fields. Nested paths use dots and brackets, e.g. <span className="font-mono">choices.text</span>,{" "}
                <span className="font-mono">answers[0]</span>.
              </p>
            </div>
            {missing.length > 0 && (
              <span className="inline-flex items-center gap-1.5 text-xs font-medium text-rose-700">
                <AlertCircle className="h-3.5 w-3.5" /> Missing {missing.join(", ")}
              </span>
            )}
          </div>
          <datalist id="schema-paths">
            {paths.map((p) => (
              <option key={p} value={p} />
            ))}
          </datalist>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th className="w-44">Canonical field</th>
                  <th>Source</th>
                  <th>Transforms</th>
                  <th className="w-28">Default</th>
                  <th className="w-8" />
                </tr>
              </thead>
              <tbody>
                {mapping.fields.map((f, i) => (
                  <tr key={i}>
                    <td className="align-top">
                      <span className={clsx("font-mono text-xs", required.includes(f.target) ? "font-semibold text-stone-900" : "text-stone-700")}>{f.target}</span>
                      {required.includes(f.target) && <span className="ml-1 text-rose-600">*</span>}
                    </td>
                    <td className="align-top">
                      <SourceEditor source={f.source} paths={paths} onChange={(source) => setField(i, { ...f, source })} />
                    </td>
                    <td className="whitespace-normal align-top">
                      <TransformsEditor steps={f.transforms ?? []} options={options.transforms} onChange={(transforms) => setField(i, { ...f, transforms })} />
                    </td>
                    <td className="align-top">
                      <input
                        className={clsx(inputClass, "h-9 w-24 text-xs")}
                        value={f.default === null || f.default === undefined ? "" : String(f.default)}
                        onChange={(e) => setField(i, { ...f, default: e.target.value === "" ? null : e.target.value })}
                        placeholder="—"
                      />
                    </td>
                    <td className="align-top">
                      <button
                        className="mt-2 text-stone-400 hover:text-rose-600"
                        onClick={() => onChange({ ...mapping, fields: mapping.fields.filter((_, j) => j !== i) })}
                        aria-label="Remove field"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center gap-2 border-t border-line px-5 py-3">
            <input
              list="target-suggestions"
              className={clsx(inputClass, "h-9 w-64 font-mono text-xs")}
              placeholder="input.question, metadata.source…"
              value={newTarget}
              onChange={(e) => setNewTarget(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && addField(newTarget.trim())}
            />
            <datalist id="target-suggestions">
              {suggestions.map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
            <Button variant="secondary" size="sm" onClick={() => addField(newTarget.trim())} disabled={!/^(external_id|split|subset|category|(input|reference|metadata)\.[A-Za-z_]\w*)$/.test(newTarget.trim())}>
              <Plus className="h-3.5 w-3.5" /> Add field
            </Button>
            {missing.map((m) => (
              <button key={m} className="rounded border border-dashed border-rose-300 px-2 py-1 font-mono text-xs text-rose-700 hover:bg-rose-50" onClick={() => addField(m)}>
                + {m}
              </button>
            ))}
          </div>
        </div>

        <div className="rounded-lg border border-line bg-white">
          <div className="flex items-center justify-between border-b border-line px-5 py-4">
            <div>
              <h2 className="text-base font-semibold tracking-tight">Media assets</h2>
              <p className="mt-0.5 text-xs text-stone-500">Images, audio, video or documents — embedded bytes, paths inside the ZIP, or URLs.</p>
            </div>
            <Button variant="secondary" size="sm" onClick={() => onChange({ ...mapping, assets: [...mapping.assets, { path: paths[0] ?? "", kind: "auto", role: "input", resolve: "auto" }] })}>
              <Plus className="h-3.5 w-3.5" /> Add asset field
            </Button>
          </div>
          {mapping.assets.length === 0 ? (
            <p className="px-5 py-4 text-sm text-stone-500">{task?.requires_assets ? "This task needs at least one asset field." : "No media fields mapped."}</p>
          ) : (
            <ul className="divide-y divide-line">
              {mapping.assets.map((a, i) => (
                <li key={i} className="flex flex-wrap items-center gap-2 px-5 py-3">
                  <input list="schema-paths" className={clsx(inputClass, "h-9 w-56 font-mono text-xs")} value={a.path} onChange={(e) => setAsset(i, { ...a, path: e.target.value })} />
                  <select className={clsx(inputClass, "h-9 w-32")} value={a.kind ?? "auto"} onChange={(e) => setAsset(i, { ...a, kind: e.target.value as AssetMapping["kind"] })}>
                    {["auto", "image", "audio", "video", "document"].map((k) => (
                      <option key={k} value={k}>
                        {k === "auto" ? "Detect type" : k}
                      </option>
                    ))}
                  </select>
                  <select className={clsx(inputClass, "h-9 w-40")} value={a.resolve ?? "auto"} onChange={(e) => setAsset(i, { ...a, resolve: e.target.value as AssetMapping["resolve"] })}>
                    <option value="auto">Resolve automatically</option>
                    <option value="bytes">Embedded bytes</option>
                    <option value="archive_path">Path in upload</option>
                    <option value="url">URL (reference)</option>
                  </select>
                  <button className="ml-auto text-stone-400 hover:text-rose-600" onClick={() => onChange({ ...mapping, assets: mapping.assets.filter((_, j) => j !== i) })} aria-label="Remove asset">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-6 rounded-lg border border-line bg-white px-5 py-4">
          <Toggle checked={mapping.unmapped === "metadata"} onChange={(v) => onChange({ ...mapping, unmapped: v ? "metadata" : "drop" })} label="Keep unmapped fields in metadata" />
          <label className="flex items-center gap-2 text-sm text-stone-700">
            Default split
            <input className={clsx(inputClass, "h-9 w-28")} value={mapping.default_split} onChange={(e) => onChange({ ...mapping, default_split: e.target.value || "test" })} />
          </label>
        </div>
      </div>
    </div>
  );
}
