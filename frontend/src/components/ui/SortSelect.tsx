import { ArrowDownWideNarrow, ChevronDown } from "lucide-react";

/** "Sort by <value> ⌄" — a native select styled as an outlined button. */
export function SortSelect<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
}) {
  const current = options.find((o) => o.value === value);
  return (
    <label className="relative inline-flex h-12 cursor-pointer items-center gap-2 rounded-md border border-stone-300 bg-white px-3.5 text-sm text-stone-600 hover:border-stone-400">
      <ArrowDownWideNarrow className="h-4 w-4" />
      Sort by <span className="font-semibold text-stone-900">{current?.label}</span>
      <ChevronDown className="h-4 w-4 text-stone-700" />
      <select className="absolute inset-0 cursor-pointer opacity-0" value={value} onChange={(e) => onChange(e.target.value as T)}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}
