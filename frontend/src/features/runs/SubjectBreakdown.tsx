import { useMemo, useState } from "react";

import { TableToolbar } from "@/components/ui/TableToolbar";

import { ScoreBar } from "@/components/ui/ScoreBar";
import { Tabs } from "@/components/ui/Tabs";
import type { GroupMetrics } from "@/lib/api/types";
import { fmtScore, humanize, matchesQuery } from "@/lib/format";

type Sort = "score" | "name";

export function SubjectBreakdown({
  bySubset,
  subsetCategory,
  onSelect,
}: {
  bySubset: Record<string, GroupMetrics>;
  subsetCategory: Record<string, string>;
  onSelect: (subset: string) => void;
}) {
  const [sort, setSort] = useState<Sort>("score");
  const [q, setQ] = useState("");
  const rows = useMemo(() => {
    const list = Object.entries(bySubset)
      .filter(([k]) => matchesQuery(q, k, humanize(k), subsetCategory[k]))
      .map(([k, v]) => ({ k, ...v, score: v.accuracy === null ? null : v.accuracy * 100 }));
    return sort === "name" ? list.sort((a, b) => a.k.localeCompare(b.k)) : list.sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
  }, [bySubset, sort, q, subsetCategory]);

  return (
    <div>
      <TableToolbar q={q} onQ={setQ} placeholder="Search subjects or categories">
        <Tabs<Sort> tabs={[{ value: "score", label: "By score" }, { value: "name", label: "A–Z" }]} value={sort} onChange={setSort} />
      </TableToolbar>
      <div className="max-h-[30rem] overflow-y-auto">
        <table className="table-base">
          <thead className="sticky top-0">
            <tr>
              <th>Subject</th>
              <th>Category</th>
              <th>Accuracy</th>
              <th className="text-right">Correct</th>
              <th className="text-right">Invalid</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {rows.map((r) => (
              <tr key={r.k} className="cursor-pointer" onClick={() => onSelect(r.k)} title="Show these samples">
                <td className="font-medium text-stone-800">{humanize(r.k)}</td>
                <td className="text-xs text-stone-500">{subsetCategory[r.k] ?? "—"}</td>
                <td><ScoreBar size="sm" score={r.score} ci={r.ci95 ? [r.ci95[0] * 100, r.ci95[1] * 100] : null} width="w-32" /></td>
                <td className="text-right tabular-nums">{r.correct}/{r.answered}</td>
                <td className="text-right tabular-nums text-xs">{r.invalid ? <span className="text-amber-700">{r.invalid}</span> : "0"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="px-5 py-2 text-xs text-stone-400">Small per-subject samples have wide intervals — compare with care. Mean over subjects: {fmtScore(rows.reduce((s, r) => s + (r.score ?? 0), 0) / (rows.length || 1))}</p>
    </div>
  );
}
