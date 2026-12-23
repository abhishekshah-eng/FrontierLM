import { Check, Plus } from "lucide-react";

import { buttonClass } from "@/components/ui/Button";
import { useCompareSelection } from "@/hooks/useCompareSelection";

export function CompareButton({ runId }: { runId: string | null | undefined }) {
  const { has, toggle } = useCompareSelection();
  if (!runId) {
    return (
      <button className={buttonClass("secondary", "sm")} disabled title="Not evaluated yet">
        <Plus className="h-3.5 w-3.5" /> Compare
      </button>
    );
  }
  const active = has(runId);
  return (
    <button
      type="button"
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        toggle(runId);
      }}
      className={buttonClass("secondary", "sm") + (active ? " !border-brand-300 !bg-brand-50 !text-brand-700" : "")}
    >
      {active ? <Check className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />} {active ? "Added" : "Compare"}
    </button>
  );
}
