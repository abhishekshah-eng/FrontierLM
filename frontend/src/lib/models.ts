import type { Deployment, Model, ModelCapabilities, ProviderInfo } from "@/lib/api/types";
import { humanize } from "@/lib/format";

/** Blended price per 1M tokens at a 3:1 input:output mix (typical for chat workloads). */
type Priced = { input_price_per_mtok: number | string | null; output_price_per_mtok: number | string | null };

export function blendedPrice(m: Priced): number | null {
  if (m.input_price_per_mtok == null || m.output_price_per_mtok == null) return null;
  return (3 * Number(m.input_price_per_mtok) + Number(m.output_price_per_mtok)) / 4;
}

export type Mode = "reasoning" | "standard";
export const modeOf = (caps: ModelCapabilities | undefined): Mode =>
  caps?.thinking && caps.thinking !== "none" ? "reasoning" : "standard";

export const modeLabel = (caps: ModelCapabilities | undefined) => (modeOf(caps) === "reasoning" ? "Reasoning" : "Standard");

/** Who serves a deployment, named by the provider registry (GET /providers). */
export interface ProviderRef {
  id: string;
  name: string;
}

export function providerOf(d: Deployment, providers: ProviderInfo[]): ProviderRef {
  const integration = typeof d.settings?.integration === "string" ? d.settings.integration : null;
  const byId = integration ? providers.find((p) => p.id === integration) : undefined;
  if (byId) return { id: byId.id, name: byId.name };
  const byAdapter = providers.filter((p) => p.adapter === d.adapter);
  if (byAdapter.length === 1) return { id: byAdapter[0].id, name: byAdapter[0].name };
  if (d.pathway === "gpu") return { id: "gpu", name: "Our GPUs (vLLM)" };
  return { id: d.adapter, name: humanize(d.adapter) };
}

/** One row per model per place it is served; a model with no connection yet still gets a row. */
export interface Listing {
  key: string;
  model: Model;
  deployment: Deployment | null;
  provider: ProviderRef | null;
}

export function listingsOf(models: Model[], providers: ProviderInfo[]): Listing[] {
  return models.flatMap((m): Listing[] =>
    m.deployments.length
      ? m.deployments.map((d) => ({ key: `${m.id}:${d.id}`, model: m, deployment: d, provider: providerOf(d, providers) }))
      : [{ key: m.id, model: m, deployment: null, provider: null }],
  );
}
