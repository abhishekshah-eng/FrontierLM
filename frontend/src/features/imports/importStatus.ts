import type { DatasetImport, DatasetImportSummary, ImportProgress } from "@/lib/api/types";

export const STAGES = ["fetching", "validating", "sampling", "writing", "finalizing"] as const;

export const STAGE_LABEL: Record<string, string> = {
  queued: "Queued",
  fetching: "Fetching source",
  validating: "Normalizing & validating",
  sampling: "Selecting sample",
  writing: "Writing samples & assets",
  finalizing: "Finalizing version",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

/** 0–100 progress estimate from stage + counters (indeterminate stages return null). */
export function importPercent(status: string, p: ImportProgress, totalRows: number | null | undefined): number | null {
  if (status === "completed") return 100;
  if (status !== "processing") return null;
  const stage = p.stage ?? "fetching";
  if (stage === "validating" && totalRows) return Math.min(60, ((p.rows_read ?? 0) / totalRows) * 60);
  if (stage === "sampling") return 62;
  if (stage === "writing" && p.rows_selected) return 62 + Math.min(35, ((p.rows_written ?? 0) / p.rows_selected) * 35);
  if (stage === "finalizing") return 98;
  return stage === "fetching" ? 2 : null;
}

export const isActive = (i: Pick<DatasetImport | DatasetImportSummary, "status">) =>
  ["uploading", "inspecting", "queued", "processing"].includes(i.status);
