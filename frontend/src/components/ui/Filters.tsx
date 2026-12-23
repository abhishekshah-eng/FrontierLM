import clsx from "clsx";
import { SlidersHorizontal } from "lucide-react";
import type { ReactNode } from "react";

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

export function FilterSection({ title, hint, children }: { title: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <section className="py-5">
      <h3 className="mb-3 text-sm font-medium text-stone-900">{title}</h3>
      {hint && <div className="-mt-1 mb-2 text-xs text-stone-500">{hint}</div>}
      <div className="space-y-2.5">{children}</div>
    </section>
  );
}

export function CheckRow({
  checked,
  onChange,
  label,
  count,
  icon,
}: {
  checked: boolean;
  onChange: () => void;
  label: ReactNode;
  count?: number;
  icon?: ReactNode;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-2.5 text-sm text-stone-800">
      <input type="checkbox" className="h-4 w-4 rounded border-stone-300 accent-brand-700" checked={checked} onChange={onChange} />
      {icon}
      <span className={clsx("flex-1 truncate", checked && "font-medium text-brand-700")}>{label}</span>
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
