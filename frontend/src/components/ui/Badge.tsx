import clsx from "clsx";
import type { ReactNode } from "react";

export type Tone = "neutral" | "brand" | "green" | "amber" | "red" | "violet" | "sky";

const TONES: Record<Tone, string> = {
  neutral: "bg-stone-100 text-stone-700 border-stone-200",
  brand: "bg-brand-50 text-brand-700 border-brand-200",
  green: "bg-emerald-50 text-emerald-700 border-emerald-200",
  amber: "bg-amber-50 text-amber-800 border-amber-200",
  red: "bg-rose-50 text-rose-700 border-rose-200",
  violet: "bg-violet-50 text-violet-700 border-violet-200",
  sky: "bg-sky-50 text-sky-700 border-sky-200",
};

export function Badge({ tone = "neutral", children, className, title }: {
  tone?: Tone;
  children: ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={clsx(
        "inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5 text-xs font-medium",
        TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

/** Coloured dot + label, e.g. "● Supported". */
export function StatusDot({ tone = "green", children }: { tone?: "green" | "amber" | "red" | "neutral"; children: ReactNode }) {
  const dot = { green: "bg-emerald-500", amber: "bg-amber-500", red: "bg-rose-500", neutral: "bg-stone-400" }[tone];
  const text = { green: "text-emerald-700", amber: "text-amber-700", red: "text-rose-700", neutral: "text-stone-500" }[tone];
  return (
    <span className={clsx("inline-flex items-center gap-1.5 text-xs font-medium", text)}>
      <span className={clsx("h-1.5 w-1.5 rounded-full", dot)} />
      {children}
    </span>
  );
}
