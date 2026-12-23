import clsx from "clsx";
import type { ReactNode } from "react";

/** Full-width cream banner: "<label> · <date> │ <body> … <action →>". */
export function Notice({
  icon,
  label,
  children,
  action,
  tone = "amber",
}: {
  icon?: ReactNode;
  label?: ReactNode;
  children: ReactNode;
  action?: ReactNode;
  tone?: "amber" | "brand";
}) {
  return (
    <div
      className={clsx(
        "flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border px-5 py-3.5 text-sm",
        tone === "amber" ? "border-amber-200 bg-amber-50/70" : "border-brand-200 bg-brand-50/60",
      )}
    >
      {label && (
        <span className={clsx("flex items-center gap-1.5 font-medium", tone === "amber" ? "text-amber-800" : "text-brand-700")}>
          {icon}
          {label}
        </span>
      )}
      {label && <span className="hidden h-4 w-px bg-amber-200 sm:block" />}
      <div className="min-w-0 flex-1 text-stone-800">{children}</div>
      {action && <div className="font-medium text-brand-700">{action}</div>}
    </div>
  );
}
