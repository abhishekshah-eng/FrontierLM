/** Stacked progress bar: succeeded / failed / running / remaining. */
export function ProgressBar({
  total,
  succeeded,
  failed,
  running = 0,
}: {
  total: number;
  succeeded: number;
  failed: number;
  running?: number;
}) {
  const pct = (n: number) => (total ? (n / total) * 100 : 0);
  return (
    <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-stone-100" role="progressbar" aria-valuenow={succeeded + failed} aria-valuemax={total}>
      <div className="bg-emerald-500 transition-all" style={{ width: `${pct(succeeded)}%` }} />
      <div className="bg-rose-500 transition-all" style={{ width: `${pct(failed)}%` }} />
      <div className="animate-pulse bg-brand-400 transition-all" style={{ width: `${pct(running)}%` }} />
    </div>
  );
}
