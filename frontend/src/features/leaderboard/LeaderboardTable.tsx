import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { EmptyState } from "@/components/ui/States";
import type { LeaderboardRow } from "@/lib/api/types";
import { fmtContext, fmtPct, fmtScore, fmtUsd, scoreTone } from "@/lib/format";

import { ConditionsBadge } from "./ConditionsBadge";

const CATEGORY_ORDER = ["STEM", "Humanities", "Social Sciences", "Other"];
const CATEGORY_ABBR: Record<string, string> = { STEM: "STEM", Humanities: "Hum", "Social Sciences": "Soc", Other: "Other" };

function RankCell({ rank }: { rank: number }) {
  const medal = rank === 1 ? "bg-amber-100 text-amber-800" : rank === 2 ? "bg-stone-200 text-stone-700" : rank === 3 ? "bg-orange-100 text-orange-800" : "text-stone-500";
  return <span className={`inline-flex h-7 w-7 items-center justify-center rounded-full text-sm font-bold ${medal}`}>{rank}</span>;
}

function CategoryChip({ label, value }: { label: string; value: number | null }) {
  const tone = scoreTone(value);
  const color = tone === "high" ? "text-emerald-700" : tone === "mid" ? "text-brand-700" : tone === "low" ? "text-amber-700" : "text-stone-400";
  return (
    <div className="flex flex-col items-center px-1.5" title={`${label}: ${fmtScore(value)}`}>
      <span className={`text-xs font-semibold tabular-nums ${color}`}>{fmtScore(value, 0)}</span>
      <span className="text-[10px] uppercase tracking-wide text-stone-400">{CATEGORY_ABBR[label] ?? label.slice(0, 5)}</span>
    </div>
  );
}

export function LeaderboardTable({ rows, categories }: { rows: LeaderboardRow[]; categories?: string[] }) {
  if (!rows.length) {
    return (
      <EmptyState
        title="No evaluated models yet"
        description="Run a benchmark experiment — results appear here as soon as scoring finishes."
        action={
          <Link className="link" to="/experiments/new">
            Run a benchmark →
          </Link>
        }
      />
    );
  }
  const cats =
    categories ??
    CATEGORY_ORDER.filter((c) => rows.some((r) => c in r.by_category)).concat(
      [...new Set(rows.flatMap((r) => Object.keys(r.by_category)))].filter((c) => !CATEGORY_ORDER.includes(c)),
    );

  return (
    <div className="overflow-x-auto">
      <table className="table-base">
        <thead>
          <tr>
            <th className="w-12">Rank</th>
            <th>Model</th>
            <th>Type</th>
            <th className="text-right">Context</th>
            <th>Score</th>
            {cats.length > 0 && <th>Categories</th>}
            <th className="text-right">Coverage</th>
            <th className="text-right" title="Output price per 1M tokens">
              Price / 1M out
            </th>
            <th>Evidence</th>
            <th />
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100 bg-white">
          {rows.map((r) => (
            <tr key={r.run_id}>
              <td>
                <RankCell rank={r.rank} />
              </td>
              <td>
                <Link to={`/models/${r.model.slug}`} className="font-semibold text-stone-900 hover:text-brand-700">
                  {r.model.display_name}
                </Link>
                <div className="text-xs text-stone-500">{r.model.provider}</div>
              </td>
              <td>
                {r.model.model_type === "open_weight" ? <Badge tone="violet">Open weight</Badge> : <Badge tone="sky">Proprietary</Badge>}
              </td>
              <td className="text-right tabular-nums">{fmtContext(r.model.context_window)}</td>
              <td>
                <ScoreBar score={r.score} ci={r.ci95} />
                {r.ci95 && (
                  <div className="mt-0.5 pl-[3.6rem] text-[11px] tabular-nums text-stone-400">
                    95% CI {fmtScore(r.ci95[0])}–{fmtScore(r.ci95[1])} · n={r.answered.toLocaleString()}
                  </div>
                )}
              </td>
              {cats.length > 0 && (
                <td>
                  <div className="flex divide-x divide-stone-100">
                    {cats.map((c) => (
                      <CategoryChip key={c} label={c} value={r.by_category[c] ?? null} />
                    ))}
                  </div>
                </td>
              )}
              <td className="text-right tabular-nums">
                <span className={r.coverage < 1 ? "text-amber-700" : ""}>{fmtPct(r.coverage, 0)}</span>
              </td>
              <td className="text-right tabular-nums">{fmtUsd(r.model.output_price_per_mtok)}</td>
              <td>
                <ConditionsBadge conditions={r.conditions} comparable={r.comparable} />
              </td>
              <td className="text-right">
                <Link to={`/runs/${r.run_id}`} className="link text-xs">
                  Details →
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
