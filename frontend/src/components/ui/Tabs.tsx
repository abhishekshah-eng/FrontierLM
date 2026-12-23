import clsx from "clsx";

/** Segmented control (grey track, white active segment). */
export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  full,
}: {
  tabs: { value: T; label: string; count?: number }[];
  value: T;
  onChange: (v: T) => void;
  full?: boolean;
}) {
  return (
    <div className={clsx("inline-flex gap-0.5 rounded-md bg-stone-100 p-0.5", full && "flex w-full")}>
      {tabs.map((t) => (
        <button
          key={t.value}
          type="button"
          onClick={() => onChange(t.value)}
          className={clsx(
            "rounded px-3 py-1.5 text-sm transition-colors",
            full && "flex-1",
            value === t.value ? "bg-white font-medium text-stone-900 shadow-sm ring-1 ring-line" : "text-stone-600 hover:text-stone-900",
          )}
        >
          {t.label}
          {t.count !== undefined && <span className="ml-1.5 text-xs text-stone-400">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}
