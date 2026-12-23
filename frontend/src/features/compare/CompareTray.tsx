import { ArrowRight, X } from "lucide-react";
import { Link, useLocation } from "react-router-dom";

import { buttonClass } from "@/components/ui/Button";
import { MAX_COMPARE, useCompareSelection } from "@/hooks/useCompareSelection";

/** Floating bar shown while runs are queued for comparison. */
export function CompareTray() {
  const { selected, clear } = useCompareSelection();
  const { pathname } = useLocation();
  if (!selected.length || pathname === "/compare") return null;
  return (
    <div className="fixed inset-x-0 bottom-5 z-40 flex justify-center px-4">
      <div className="flex items-center gap-4 rounded-lg border border-stone-800 bg-stone-900 px-4 py-2.5 text-sm text-white shadow-xl">
        <span>
          <span className="font-semibold tabular-nums">{selected.length}</span>
          <span className="text-stone-400"> / {MAX_COMPARE} selected for comparison</span>
        </span>
        <button onClick={clear} className="flex items-center gap-1 text-stone-400 hover:text-white">
          <X className="h-3.5 w-3.5" /> Clear
        </button>
        <Link to={`/compare?runs=${selected.join(",")}`} className={buttonClass("primary", "sm") + " !border-white !bg-white !text-stone-900"}>
          Compare <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </div>
    </div>
  );
}
