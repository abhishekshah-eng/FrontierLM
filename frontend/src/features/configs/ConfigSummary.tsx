import { Badge } from "@/components/ui/Badge";
import type { GenerationParams, ProviderOptions } from "@/lib/api/types";

const LABELS: Record<string, string> = {
  temperature: "temp",
  top_p: "top_p",
  top_k: "top_k",
  max_output_tokens: "max tokens",
  seed: "seed",
  thinking_budget: "thinking",
  thinking_level: "thinking",
};

function fmt(key: string, value: unknown): string {
  if (key === "thinking_budget") return value === 0 ? "off" : value === -1 ? "dynamic" : `${value} tok`;
  if (key === "max_output_tokens" && typeof value === "number") return value >= 1000 ? `${+(value / 1000).toFixed(1)}k` : String(value);
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** Compact chips describing a config: generation settings + provider-specific options. */
export function ConfigSummary({ params, options }: { params: GenerationParams; options?: ProviderOptions }) {
  const gen = Object.entries(params).filter(
    ([k, v]) => v !== null && v !== undefined && !(Array.isArray(v) && v.length === 0) && k !== "stop_sequences",
  );
  const opts = Object.entries(options ?? {}).flatMap(([adapter, o]) =>
    Object.entries(o).map(([k, v]) => ({ adapter, k, v })),
  );
  return (
    <div className="flex flex-wrap gap-1">
      {gen.map(([k, v]) => (
        <Badge key={k} tone="neutral" className="font-mono">
          {LABELS[k] ?? k}: {fmt(k, v)}
        </Badge>
      ))}
      {opts.map(({ adapter, k, v }) => (
        <Badge key={`${adapter}.${k}`} tone={k.startsWith("thinking") || k === "reasoning_effort" ? "violet" : "sky"} className="font-mono" title={`provider_options.${adapter}.${k}`}>
          {LABELS[k] ?? k}: {fmt(k, v)}
        </Badge>
      ))}
    </div>
  );
}
