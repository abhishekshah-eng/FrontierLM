import type { ExperimentStatus, RunStatus } from "@/lib/api/types";

import { Badge, type Tone } from "./Badge";

const TONE: Record<ExperimentStatus | RunStatus | string, Tone> = {
  draft: "neutral",
  pending: "neutral",
  running: "brand",
  evaluating: "violet",
  paused: "amber",
  completed: "green",
  failed: "red",
  cancelled: "neutral",
  importing: "brand",
  ready: "green",
};

export function StatusBadge({ status }: { status: string }) {
  const live = status === "running" || status === "evaluating" || status === "importing";
  return (
    <Badge tone={TONE[status] ?? "neutral"}>
      {live && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}
      {status}
    </Badge>
  );
}
