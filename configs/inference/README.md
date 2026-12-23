# Inference configs

One YAML file per model configuration, named **`<model-id>--<variant>.yaml`**. The file name is the
config's unique id and must equal the `id:` field; `<model-id>` must exist in the model registry.

```yaml
id: gemini-2.5-flash--thinking-low   # = file name
model: gemini-2.5-flash              # registry model id
name: Thinking (1k budget)
description: Why this config exists
tags: [thinking]
generation:                          # common to every provider
  temperature: 0
  max_output_tokens: 4096
  top_p: null
  top_k: null
  seed: null
  stop_sequences: []
provider_options:                    # model/provider-specific, validated by the adapter
  gemini:
    thinking_budget: 1024            # 0 = off, -1 = dynamic (Gemini 2.5)
    # thinking_level: high           # Gemini 3 models use a level instead
    include_thoughts: false
```

Options per adapter (see `GET /api/v1/inference-configs/options-schema`):

| Adapter | Options |
|---|---|
| `gemini` | `thinking_budget`, `thinking_level`, `include_thoughts`, `response_mime_type`, `safety_settings` |
| `openai_compatible` (vLLM, OpenAI-style) | `reasoning_effort`, `presence_penalty`, `frequency_penalty`, `min_p`, `repetition_penalty`, `chat_template_kwargs` |
| `mock` | none |

Options are checked against the model's capabilities — e.g. a model without a thinking mode rejects
thinking options, and Gemini 2.5 Pro rejects `thinking_budget: 0` because its thinking cannot be disabled.

**Workflow:** edit/add files → `frontierlm configs validate` (CI) → `frontierlm configs sync` (runs on
every `docker compose up`). Changed content becomes a new version in Postgres; old versions are kept so
past experiments stay reproducible. Configs can also be added from the UI (Configs page) or
`POST /api/v1/inference-configs`.
