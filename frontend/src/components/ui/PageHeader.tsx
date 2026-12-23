import type { ReactNode } from "react";

/** Large title, an inline stats line ("4 models · 1 benchmark · December 2026"), description and actions. */
export function PageHeader({
  title,
  meta,
  description,
  actions,
  children,
}: {
  title: ReactNode;
  meta?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="mb-8 flex flex-wrap items-start justify-between gap-6">
      <div className="min-w-0">
        <h1 className="text-[2rem] font-semibold leading-tight tracking-tight text-stone-900">{title}</h1>
        {meta && <div className="mt-2 text-sm text-stone-500">{meta}</div>}
        {description && <p className="mt-3 max-w-3xl text-sm leading-relaxed text-stone-600">{description}</p>}
        {children}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

/** "1,098 models · 882 families · December 2026" with bold numbers. */
export function MetaLine({ items }: { items: (ReactNode | [ReactNode, string])[] }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {items.map((it, i) => (
        <span key={i} className="flex items-center gap-2">
          {i > 0 && <span className="text-stone-300">·</span>}
          {Array.isArray(it) ? (
            <span>
              <span className="font-semibold text-stone-900 tabular-nums">{it[0]}</span> {it[1]}
            </span>
          ) : (
            it
          )}
        </span>
      ))}
    </span>
  );
}
