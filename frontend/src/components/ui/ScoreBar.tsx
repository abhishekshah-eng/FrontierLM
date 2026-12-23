import clsx from "clsx";

import { fmtScore, scoreTone } from "@/lib/format";

const BAR = { high: "bg-emerald-500", mid: "bg-brand-500", low: "bg-amber-500", none: "bg-stone-300" };

/** Score 0–100 as a number + horizontal bar, with an optional confidence-interval whisker. */
export function ScoreBar({
  score,
  ci,
  width = "w-28",
  showValue = true,
  size = "md",
}: {
  score: number | null | undefined;
  ci?: [number, number] | null;
  width?: string;
  showValue?: boolean;
  size?: "sm" | "md";
}) {
  const tone = scoreTone(score);
  return (
    <div className="flex items-center gap-2.5">
      {showValue && (
        <span className={clsx("w-12 text-right font-semibold tabular-nums", size === "sm" ? "text-xs" : "text-sm")}>
          {fmtScore(score)}
        </span>
      )}
      <div className={clsx("relative overflow-hidden rounded-full bg-stone-100", width, size === "sm" ? "h-1.5" : "h-2")}>
        {score !== null && score !== undefined && (
          <div className={clsx("absolute inset-y-0 left-0 rounded-full", BAR[tone])} style={{ width: `${score}%` }} />
        )}
        {ci && (
          <div
            className="absolute inset-y-0 border-x border-stone-700/40 bg-stone-900/10"
            style={{ left: `${ci[0]}%`, width: `${Math.max(ci[1] - ci[0], 0.5)}%` }}
            title={`95% CI ${ci[0].toFixed(1)}–${ci[1].toFixed(1)}`}
          />
        )}
      </div>
    </div>
  );
}
