import clsx from "clsx";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import { Children, useState, type ReactNode } from "react";

/** Left filter sidebar: "Filters · Reset" header and stacked sections. */
export function FilterPanel({ onReset, children }: { onReset?: () => void; children: ReactNode }) {
  return (
    <aside className="rounded-lg border border-line bg-white px-5 py-4">
      <div className="flex items-center justify-between border-b border-line pb-4">
        <span className="flex items-center gap-2 text-lg font-medium text-stone-900">
          <SlidersHorizontal className="h-4 w-4" /> Filters
        </span>
        {onReset && (
          <button type="button" onClick={onReset} className="text-xs text-stone-500 hover:text-stone-900">
            Reset
          </button>
        )}
      </div>
      <div className="divide-y divide-line">{children}</div>
    </aside>
  );
}

/** A titled group of filter rows. Long lists show the first `limit` rows and a "Show N more" toggle. */
export function FilterSection({
  title,
  hint,
  limit = 6,
  children,
}: {
  title: string;
  hint?: ReactNode;
  limit?: number;
  children: ReactNode;
}) {
  const [expanded, setExpanded] = useState(false);
  const items = Children.toArray(children);
  const hidden = items.length - limit;
  // a single extra row isn't worth a toggle
  const shown = expanded || hidden <= 1 ? items : items.slice(0, limit);
  return (
    <section className="py-5">
      <h3 className="mb-3 text-sm font-medium text-stone-900">{title}</h3>
      {hint && <div className="-mt-1 mb-2 text-xs text-stone-500">{hint}</div>}
      <div className="space-y-2.5">{shown}</div>
      {hidden > 1 && (
        <button
          type="button"
          onClick={() => setExpanded((e) => !e)}
          className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-brand-700 hover:underline"
        >
          {expanded ? "Show less" : `Show ${hidden} more`}
          <ChevronDown className={clsx("h-3.5 w-3.5 transition-transform", expanded && "rotate-180")} />
        </button>
      )}
    </section>
  );
}

export function CheckRow({
  checked,
  onChange,
  label,
  count,
  icon,
  hint,
}: {
  checked: boolean;
  onChange: () => void;
  label: ReactNode;
  count?: number;
  icon?: ReactNode;
  /** Muted text after the label, e.g. to tell apart two options with the same name. */
  hint?: ReactNode;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-2.5 text-sm text-stone-800">
      <input type="checkbox" className="h-4 w-4 rounded border-stone-300 accent-brand-700" checked={checked} onChange={onChange} />
      {icon}
      <span className={clsx("min-w-0 flex-1 truncate", checked && "font-medium text-brand-700")}>
        {label}
        {hint && <span className="ml-1.5 text-xs font-normal text-stone-500">{hint}</span>}
      </span>
      {count !== undefined && <span className="text-xs tabular-nums text-stone-500">{count}</span>}
    </label>
  );
}

export function RadioRow({ checked, onChange, label, name }: { checked: boolean; onChange: () => void; label: ReactNode; name: string }) {
  return (
    <label className="flex cursor-pointer items-center gap-2.5 text-sm text-stone-800">
      <input type="radio" name={name} className="h-4 w-4 accent-brand-700" checked={checked} onChange={onChange} />
      <span className={clsx(checked && "text-brand-700")}>{label}</span>
    </label>
  );
}
