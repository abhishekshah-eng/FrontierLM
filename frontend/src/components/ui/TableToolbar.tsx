import clsx from "clsx";
import type { ReactNode } from "react";

import { SearchInput } from "./SearchInput";

/** Search bar (+ optional filters/sort on the right) that sits on top of every data table. */
export function TableToolbar({
  q,
  onQ,
  placeholder,
  children,
  summary,
  shortcut = false,
  className,
}: {
  q: string;
  onQ: (v: string) => void;
  placeholder: string;
  children?: ReactNode;
  summary?: ReactNode;
  shortcut?: boolean;
  className?: string;
}) {
  return (
    <div className={clsx("border-b border-line px-5 py-3", className)}>
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput size="md" className="min-w-[14rem] flex-1" value={q} onChange={onQ} placeholder={placeholder} shortcut={shortcut} />
        {children}
      </div>
      {summary && <div className="mt-2 text-xs text-stone-500">{summary}</div>}
    </div>
  );
}

/** Compact native select styled like BenchLM's outlined controls (h-10). */
export function SelectControl<T extends string>({
  value,
  onChange,
  options,
  className,
  label,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string }[];
  className?: string;
  label?: string;
}) {
  return (
    <select
      aria-label={label}
      className={clsx(
        "h-10 rounded-md border border-stone-300 bg-white px-3 pr-8 text-sm text-stone-800 hover:border-stone-400 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20",
        className,
      )}
      value={value}
      onChange={(e) => onChange(e.target.value as T)}
    >
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
