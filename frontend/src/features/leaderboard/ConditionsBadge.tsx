import { Badge } from "@/components/ui/Badge";
import type { Conditions } from "@/lib/api/types";

export function conditionsSummary(c: Conditions): string {
  const gen = Object.entries(c.generation)
    .map(([k, v]) => `${k}=${v}`)
    .join(", ");
  return [
    `Prompt ${c.prompt}`,
    `${c.num_shots}-shot`,
    `split ${c.split} (dataset v${c.dataset_version})`,
    `samples: ${c.sample_scope}`,
    `evaluator ${c.evaluator}`,
    gen && `generation: ${gen}`,
  ]
    .filter(Boolean)
    .join("\n");
}

/** BenchLM-style evidence label: is this score measured under the reference conditions? */
export function ConditionsBadge({ conditions, comparable }: { conditions: Conditions; comparable: boolean }) {
  const full = conditions.sample_scope === "full";
  return (
    <div className="flex flex-col items-start gap-1" title={conditionsSummary(conditions)}>
      {comparable ? <Badge tone="green">✓ Comparable</Badge> : <Badge tone="amber">⚠ Different conditions</Badge>}
      <span className="text-[11px] text-stone-500">
        {conditions.num_shots}-shot · {full ? "full set" : "subset"}
      </span>
    </div>
  );
}
