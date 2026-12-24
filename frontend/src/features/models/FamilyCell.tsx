import clsx from "clsx";
import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type { Model } from "@/lib/api/types";

/** "Model family" column: the family name, and the other models sharing it (expands in place). */
export function FamilyCell({
  model,
  siblings,
}: {
  model: Model;
  siblings: Model[];
}) {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open]);

  if (!model.family) return <span className="text-sm text-stone-400">—</span>;
  if (!siblings.length)
    return (
      <div>
        <div className="text-sm text-stone-900">{model.family}</div>
        <div className="text-xs text-stone-500">No other versions</div>
      </div>
    );

  return (
    <div onClick={(e) => e.stopPropagation()}>
      <button
        type="button"
        className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 hover:underline"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        {siblings.length} other version{siblings.length === 1 ? "" : "s"}
        <ChevronDown
          className={clsx(
            "h-3.5 w-3.5 transition-transform",
            open && "rotate-180",
          )}
        />
      </button>
      <div className="text-xs text-stone-500">{model.family}</div>
      {open && (
        <ul className="mt-2 space-y-1 border-l border-line pl-3">
          {siblings.map((s) => (
            <li key={s.id}>
              <Link
                to={`/models/${s.slug}`}
                className="block text-sm text-stone-800 hover:text-brand-700 hover:underline"
              >
                {s.display_name}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
