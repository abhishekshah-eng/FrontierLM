import clsx from "clsx";
import { ChevronDown, ChevronRight, CornerDownRight } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { FileIcon } from "@/components/ui/FileIcon";
import { collectionTree } from "@/features/datasets/CollectionPage";
import { taskLabel } from "@/features/datasets/taskTypes";
import type { Collection, CollectionDataset, CollectionVersion } from "@/lib/api/types";
import { fmtInt } from "@/lib/format";

/** dataset id → the splits (one per JSONL file) chosen for it */
export type Selection = Record<string, Set<string>>;

export const latestReady = (d: CollectionDataset): CollectionVersion | undefined =>
  d.versions.filter((v) => v.status === "ready").sort((a, b) => b.version - a.version)[0];

/** The dataset's own JSONL files as (name, split, records). Falls back to the version's splits
 * for collections imported before file names were recorded. */
export function ownFiles(d: CollectionDataset) {
  const v = latestReady(d);
  const counts = v?.splits ?? {};
  const named = d.files.filter((f) => f.split && counts[f.split] !== undefined);
  if (named.length) return named.map((f) => ({ name: f.name, split: f.split!, records: counts[f.split!] ?? f.records ?? 0 }));
  return Object.entries(counts).map(([split, n]) => ({ name: split, split, records: n }));
}

function Check({ state, onChange, label, disabled }: { state: boolean | "some"; onChange: (on: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <input
      type="checkbox"
      className="h-4 w-4"
      aria-label={label}
      disabled={disabled}
      checked={state === true}
      ref={(el) => {
        if (el) el.indeterminate = state === "some";
      }}
      onChange={(e) => onChange(e.target.checked)}
    />
  );
}

/** Pick datasets (and single JSONL files) from a collection's tree. Ticking a dataset picks only
 * its own files; "with nested" also picks every dataset below it. */
export function CollectionPicker({
  collection,
  selection,
  onSelection,
}: {
  collection: Collection;
  selection: Selection;
  onSelection: (s: Selection) => void;
}) {
  const rows = useMemo(() => collectionTree(collection.datasets), [collection]);
  const descendants = useMemo(() => {
    const kids = new Map<string, string[]>();
    for (const d of collection.datasets) if (d.parent_id) kids.set(d.parent_id, [...(kids.get(d.parent_id) ?? []), d.id]);
    const all = (id: string): string[] => (kids.get(id) ?? []).flatMap((k) => [k, ...all(k)]);
    return new Map(collection.datasets.map((d) => [d.id, all(d.id)]));
  }, [collection]);
  const byId = useMemo(() => new Map(collection.datasets.map((d) => [d.id, d])), [collection]);
  const records = (d: CollectionDataset) => latestReady(d)?.num_samples ?? 0;
  // datasets with records, plus empty ones (e.g. the root folder) that have some below them
  const shown = rows.filter(({ d }) => records(d) > 0 || (descendants.get(d.id) ?? []).some((id) => records(byId.get(id)!) > 0));
  const [open, setOpen] = useState<Set<string>>(new Set());

  const own = (d: CollectionDataset): boolean | "some" => {
    const files = ownFiles(d);
    const n = files.filter((f) => selection[d.id]?.has(f.split)).length;
    return n === 0 ? false : n === files.length ? true : "some";
  };
  const withOwn = (s: Selection, d: CollectionDataset, on: boolean) => {
    const next = { ...s };
    if (on && records(d) > 0) next[d.id] = new Set(ownFiles(d).map((f) => f.split));
    else delete next[d.id];
    return next;
  };
  const nestedState = (d: CollectionDataset): boolean | "some" => {
    const ids = (descendants.get(d.id) ?? []).filter((id) => records(byId.get(id)!) > 0);
    const states = ids.map((id) => own(byId.get(id)!));
    if (states.every((x) => x === true)) return true;
    return states.some((x) => x !== false) ? "some" : false;
  };
  const setNested = (d: CollectionDataset, on: boolean) => {
    let next = records(d) > 0 && on ? withOwn(selection, d, true) : { ...selection };
    for (const id of descendants.get(d.id) ?? []) next = withOwn(next, byId.get(id)!, on);
    onSelection(next);
  };
  const toggleFile = (d: CollectionDataset, split: string, on: boolean) => {
    const cur = new Set(selection[d.id] ?? []);
    if (on) cur.add(split);
    else cur.delete(split);
    const next = { ...selection };
    if (cur.size) next[d.id] = cur;
    else delete next[d.id];
    onSelection(next);
  };

  return (
    <div className="overflow-x-auto rounded-lg border border-line">
      <table className="table-base">
        <thead>
          <tr>
            <th className="w-10" />
            <th>Dataset / JSONL file</th>
            <th>Task</th>
            <th className="text-right">Records</th>
            <th>Nested datasets</th>
          </tr>
        </thead>
        <tbody>
          {shown.flatMap(({ d, depth }) => {
            const files = ownFiles(d);
            const nested = (descendants.get(d.id) ?? []).filter((id) => records(byId.get(id)!) > 0);
            const expanded = open.has(d.id);
            const hasRecords = records(d) > 0;
            const row = (
              <tr key={d.id}>
                <td>
                  {hasRecords && <Check state={own(d)} label={`Select ${d.name}`} onChange={(on) => onSelection(withOwn(selection, d, on))} />}
                </td>
                <td>
                  <span className="flex items-center gap-1.5" style={{ paddingLeft: depth * 20 }}>
                    {depth > 0 && <CornerDownRight className="h-3.5 w-3.5 shrink-0 text-stone-300" />}
                    {hasRecords ? (
                      <button
                        type="button"
                        className="flex items-center gap-1 font-medium text-stone-900 hover:text-brand-700"
                        onClick={() => setOpen((s) => new Set(s.has(d.id) ? [...s].filter((x) => x !== d.id) : [...s, d.id]))}
                        aria-expanded={expanded}
                      >
                        {expanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                        {d.name}
                      </button>
                    ) : (
                      <span className="font-medium text-stone-500">{d.name}</span>
                    )}
                    {d.is_root && <Badge>Root</Badge>}
                    <span className="text-xs text-stone-400">
                      {hasRecords ? `${files.length} ${files.length === 1 ? "file" : "files"}` : "folder only"}
                    </span>
                  </span>
                </td>
                <td className="text-xs text-stone-600">{hasRecords ? taskLabel(d.task_type) : "—"}</td>
                <td className="text-right tabular-nums">{hasRecords ? fmtInt(records(d)) : "—"}</td>
                <td>
                  {nested.length > 0 && (
                    <label className="flex cursor-pointer items-center gap-2 text-xs text-stone-700">
                      <Check state={nestedState(d)} label={`Include datasets nested in ${d.name}`} onChange={(on) => setNested(d, on)} />
                      {hasRecords ? "With" : "Select"} {nested.length} nested
                    </label>
                  )}
                </td>
              </tr>
            );
            const fileRows = expanded
              ? files.map((f) => (
                  <tr key={`${d.id}:${f.split}`} className={clsx(!selection[d.id]?.has(f.split) && "text-stone-500")}>
                    <td />
                    <td>
                      <label className="flex cursor-pointer items-center gap-2" style={{ paddingLeft: depth * 20 + 28 }}>
                        <Check state={!!selection[d.id]?.has(f.split)} label={`Select ${f.name}`} onChange={(on) => toggleFile(d, f.split, on)} />
                        <FileIcon name={f.name.includes(".") ? f.name : `${f.name}.jsonl`} />
                        <span className="font-mono text-xs">{f.name}</span>
                      </label>
                    </td>
                    <td className="text-xs text-stone-500">split · {f.split}</td>
                    <td className="text-right tabular-nums">{fmtInt(f.records)}</td>
                    <td />
                  </tr>
                ))
              : [];
            return [row, ...fileRows];
          })}
        </tbody>
      </table>
    </div>
  );
}
