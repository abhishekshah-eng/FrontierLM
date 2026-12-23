import type { ModelCapabilities } from "@/lib/api/types";

/** Blended price per 1M tokens at a 3:1 input:output mix (typical for chat workloads). */
type Priced = { input_price_per_mtok: number | string | null; output_price_per_mtok: number | string | null };

export function blendedPrice(m: Priced): number | null {
  if (m.input_price_per_mtok == null || m.output_price_per_mtok == null) return null;
  return (3 * Number(m.input_price_per_mtok) + Number(m.output_price_per_mtok)) / 4;
}

export type Mode = "reasoning" | "standard";
export const modeOf = (caps: ModelCapabilities | undefined): Mode =>
  caps?.thinking && caps.thinking !== "none" ? "reasoning" : "standard";

export const modeLabel = (caps: ModelCapabilities | undefined) =>
  caps?.thinking === "required" ? "Reasoning (always on)" : caps?.thinking === "optional" ? "Reasoning" : "Standard";
