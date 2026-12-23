import clsx from "clsx";

/** Big score with the decimals de-emphasised: 95.<span>2</span>. */
export function ScoreValue({ score, size = "lg" }: { score: number | null | undefined; size?: "md" | "lg" | "xl" }) {
  if (score === null || score === undefined) return <span className="text-stone-400">—</span>;
  const [int, dec] = score.toFixed(1).split(".");
  return (
    <span className={clsx("font-medium tabular-nums tracking-tight text-stone-900", { md: "text-base", lg: "text-xl", xl: "text-4xl" }[size])}>
      {int}
      <span className="text-stone-500">.{dec}</span>
    </span>
  );
}
