import type { Model } from "@/lib/api/types";

/** A starter YAML for a model, shaped by what the model supports. */
export function configTemplate(model: Model | undefined, variant = "my-config"): string {
  const slug = model?.slug ?? "<model-id>";
  const caps = model?.capabilities ?? {};
  const adapter = model?.deployments[0]?.adapter;
  let options = "";
  if (adapter === "gemini" && caps.thinking && caps.thinking !== "none") {
    options =
      caps.thinking_control === "level"
        ? "provider_options:\n  gemini:\n    thinking_level: low        # minimal | low | medium | high\n"
        : `provider_options:\n  gemini:\n    thinking_budget: ${caps.thinking === "required" ? 1024 : 0}        # 0 = off, -1 = dynamic${caps.thinking_budget_range ? `, ${caps.thinking_budget_range[0]}–${caps.thinking_budget_range[1]}` : ""}\n`;
  } else if (adapter === "openai_compatible") {
    options = "provider_options:\n  openai_compatible:\n    # reasoning_effort: low\n    # chat_template_kwargs: {enable_thinking: false}\n";
  }
  return `id: ${slug}--${variant}
model: ${slug}
name: My config
description: What this configuration is for
tags: []
generation:
  temperature: 0
  max_output_tokens: 1024${caps.max_output_tokens ? `        # max ${caps.max_output_tokens}` : ""}
${options}`;
}
