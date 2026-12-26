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
  uploading: "sky",
  inspecting: "brand",
  configuring: "amber",
  queued: "neutral",
  processing: "brand",
  checking: "brand",
  warning: "amber",
  unusable: "red",
  unreachable: "red",
  new: "neutral",
  cancelling: "amber",
  installed: "green",
  found: "sky",
  missing: "amber",
  downloading: "brand",
  verifying: "violet",
};

const LIVE = ["checking", "cancelling", "downloading", "verifying", "running", "evaluating", "importing", "inspecting", "processing", "uploading"];

export function StatusBadge({ status }: { status: string }) {
  const live = LIVE.includes(status);
  return (
    <Badge tone={TONE[status] ?? "neutral"}>
      {live && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}
      {status === "configuring" ? "needs setup" : status}
    </Badge>
  );
}
