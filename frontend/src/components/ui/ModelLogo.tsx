import clsx from "clsx";
import {
  type SimpleIcon,
  siAlibabacloud,
  siAnthropic,
  siClaude,
  siGoogle,
  siGooglegemini,
  siHuggingface,
  siMeta,
  siNvidia,
  siOllama,
  siOpenai,
  siPerplexity,
  siX,
} from "simple-icons";

import { ProviderLogo } from "./ProviderLogo";

import { HuggingFaceMark } from "./HuggingFaceMark";

// Brand marks (simple-icons, CC0). The model family wins over the provider, so Gemini models
// show the Gemini mark and Claude models the Claude mark. Unknown providers get a monogram tile.
const BY_MODEL: [RegExp, SimpleIcon][] = [
  [/gemini|gemma/i, siGooglegemini],
  [/claude/i, siClaude],
  [/\bgpt|\bo[1-9]\b|openai|chatgpt/i, siOpenai],
  [/llama/i, siMeta],
  [/grok/i, siX],
  [/qwen/i, siAlibabacloud],
  [/nemotron/i, siNvidia],
  [/sonar/i, siPerplexity],
];

const BY_PROVIDER: Record<string, SimpleIcon> = {
  google: siGoogle,
  openai: siOpenai,
  anthropic: siAnthropic,
  meta: siMeta,
  nvidia: siNvidia,
  alibaba: siAlibabacloud,
  qwen: siAlibabacloud,
  xai: siX,
  perplexity: siPerplexity,
  huggingface: siHuggingface,
  ollama: siOllama,
};

export function resolveLogo(provider: string, model?: string): SimpleIcon | null {
  const hit = model ? BY_MODEL.find(([re]) => re.test(model)) : undefined;
  return hit?.[1] ?? BY_PROVIDER[provider.toLowerCase().replace(/[^a-z]/g, "")] ?? null;
}

/** Logo tile for a model (falls back to the provider's logo, then to a monogram). */
export function ModelLogo({ provider, model, size = "md" }: { provider: string; model?: string; size?: "sm" | "md" }) {
  const icon = resolveLogo(provider, model);
  if (!icon && provider.toLowerCase() === "azure") return <ProviderLogo provider="azure" size={size} />;
  const box = clsx(
    "inline-flex shrink-0 items-center justify-center rounded-md border border-line bg-tile",
    size === "md" ? "h-9 w-9" : "h-6 w-6",
  );
  if (!icon) {
    const initials = provider.replace(/[^A-Za-z0-9 ]/g, "").split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase() || "?";
    return (
      <span className={clsx(box, "font-semibold text-[#3b3689]", size === "md" ? "text-xs" : "text-[9px]")} title={provider}>
        {initials}
      </span>
    );
  }
  if (icon === siHuggingface)
    return (
      <span className={box} title={provider}>
        <HuggingFaceMark size={size === "md" ? 20 : 14} />
      </span>
    );
  const dark = ["000000", "191919"].includes(icon.hex);
  return (
    <span className={box} title={`${provider}${model ? ` · ${model}` : ""}`}>
      <svg role="img" viewBox="0 0 24 24" className={size === "md" ? "h-5 w-5" : "h-3.5 w-3.5"} fill={dark ? "#1c1917" : `#${icon.hex}`}>
        <title>{icon.title}</title>
        <path d={icon.path} />
      </svg>
    </span>
  );
}
