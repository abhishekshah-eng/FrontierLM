# FrontierLM

A benchmarking platform for frontier AI models — **API models** (Gemini today; OpenAI / Anthropic next) and
**GPU-hosted open-weight models** (vLLM / SGLang through the OpenAI-compatible adapter).
The UI follows the [BenchLM.ai](https://benchlm.ai) model: leaderboards, benchmark and model directories,
compare and methodology — but every score comes from our own reproducible runs.

**MVP scope:** MMLU (57 subjects, 14,042 test questions) on the Gemini API, end to end.

```
Dataset version ─► Prompt version ─► Experiment (frozen manifest) ─► Jobs (sample × model)
      │                                                                  │  Redis Streams
      ▼                                                                  ▼
 S3 (Parquet)                                         Inference workers ─► Adapter (Gemini / vLLM / mock)
 Postgres (samples)                                          │ results (stored once)
                                                             ▼
                              Evaluation workers ─► scores + metrics ─► Leaderboard / Compare / Inspector
```

## Quick start (Docker)

```bash
cp .env.example .env          # then set GEMINI_API_KEY=... in .env (never commit it)
make up                       # postgres, redis, object store, migrations+seed, api, workers, web
docker compose exec api frontierlm dataset import mmlu    # or use the Datasets page
```

Open **http://localhost:3000** → *Run benchmark* → pick MMLU, a sample scope (start with the smoke test or 10 per
subject — the Gemini free tier allows only 5–15 requests/minute) and the Gemini models → *Start*.

API docs: http://localhost:8000/api/v1/docs · Health: `/ready` · Queues: `/queues` · Prometheus: `/metrics`

> No key yet? Select **Mock (random baseline)** after creating it (see *Offline smoke test* below) — it exercises
> the entire pipeline with no network calls and should score ≈25% on MMLU.

## Local development

```bash
make setup        # .venv + backend deps, frontend deps, .env
make infra        # postgres, redis, object store in Docker
make migrate seed import-mmlu
make api          # http://localhost:8000
make worker       # all queues
make web          # http://localhost:5173 (proxies /api to :8000)
make check        # ruff + pytest + tsc
```

## Repository layout

```
backend/src/frontierlm/
  core/          settings, logging, errors, hashing, shared schemas
  db/            SQLAlchemy base + async sessions          migrations/ (Alembic)
  infra/         object store (S3), Redis Streams queue, GCRA rate limiter, Prometheus metrics
  modules/       one package per domain, each with models · schemas · service · router
    datasets/      loaders (MMLU), versioned import, sample browsing
    prompts/       versioned Jinja templates, sandboxed renderer, few-shot selection
    registry/      models + capabilities · deployments (API/GPU, credential *ref*, RPM)
    inference_configs/  versioned YAML configs: parser, validation, sync, API
    experiments/   protocol, frozen manifest, lifecycle, progress, sample inspector
    inference/     adapters (gemini, openai_compatible, mock), orchestrator, job executor
    evaluation/    evaluators (mcq_letter, exact_match), metrics (Wilson CI), re-scoring
    leaderboard/   rankings, comparable-conditions check, model scores, overview
  workers/       queue consumers (control, inference, evaluation) + reconciler
  cli.py         frontierlm api | worker | seed | dataset import | configs validate/sync
configs/inference/  one YAML per model configuration: <model-id>--<variant>.yaml
frontend/src/
  lib/api/       typed client, types, endpoints        hooks/  React Query hooks
  components/    ui primitives + app layout            features/  one folder per page area
```

## Design decisions

| Concern | Decision |
|---|---|
| Reproducibility | Dataset, prompt and inference config are immutable + content-addressed. An experiment freezes them (and the protocol and evaluator version) into a checksummed manifest. |
| Inference configs | YAML files named `<model-id>--<variant>.yaml` (e.g. `gemini-2.5-flash--thinking-low`). Common `generation` settings + a per-adapter `provider_options` block (thinking budget/level, reasoning effort…), validated against the adapter's options schema and the model's capabilities (e.g. Pro can't disable thinking). Stored in Postgres (raw YAML + parsed fields + checksum); edits become a new version, so past experiments keep the exact config they ran with. |
| Source of truth | Postgres owns job state; Redis Streams messages carry only IDs (at-least-once, idempotent consumers, `XAUTOCLAIM` for crashed workers, periodic reconciler). |
| Idempotency | `job_key = sha256(run, sample, generation)` with `ON CONFLICT DO NOTHING`; jobs are claimed with a lease. |
| Rate limits | Redis GCRA limiter shared by all workers, per deployment RPM; retries use exponential backoff + jitter and honour provider `RetryInfo`. |
| Failures | Standard error codes. Transient → retry. Run-fatal (bad key, daily quota, unknown model) → **auto-pause** the run, keep jobs queued, resume later. Every failed attempt is recorded. |
| Evaluation | Independent of inference: outputs are stored once and can be re-scored with a newer evaluator at zero API cost. |
| Honest metrics | Accuracy over answered questions, coverage shown separately, Wilson 95% CI, conditions badge when rows are not apples-to-apples, no interpolation. |
| Secrets | Deployments store the *name* of an env var (`GEMINI_API_KEY`), never the key. `.env` is git-ignored. |
| Object storage | Any S3 API. Docker uses SeaweedFS (MinIO no longer publishes images); point `S3_*` at AWS S3 in production. |

## Offline smoke test (no API key)

```bash
curl -X POST localhost:8000/api/v1/models -H 'content-type: application/json' \
  -d '{"slug":"mock-random","display_name":"Mock (random baseline)","provider":"FrontierLM","model_type":"open_weight"}'
curl -X POST localhost:8000/api/v1/deployments -H 'content-type: application/json' \
  -d '{"model_slug":"mock-random","name":"mock-random (local)","adapter":"mock","provider_model_id":"mock","max_concurrency":16,"settings":{"failure_rate":0.1}}'
```

`failure_rate` injects retryable provider errors so you can watch retries and the failure-analysis panel.

## Adding things

- **A benchmark:** add a `DatasetLoader` in `modules/datasets/loaders/` and register it; add a prompt (seed or API) and, if needed, an evaluator.
- **A provider:** add an `InferenceAdapter` in `modules/inference/adapters/` mapping to/from the standard request/response and error codes.
- **A GPU model:** create a deployment with `adapter: openai_compatible`, `pathway: gpu`, `endpoint_url: http://<vllm-host>:8000/v1`.

## Roadmap

1. More benchmarks (GSM8K, GPQA, HumanEval with sandboxed execution, MMLU-Pro) → BenchLM-style weighted overall score.
2. OpenAI and Anthropic adapters; vLLM deployment automation.
3. gRPC API alongside REST; auth/RBAC; Grafana dashboards on the existing Prometheus metrics.

## Inference configs

```bash
# add or edit configs/inference/<model-id>--<variant>.yaml, then
frontierlm configs validate          # offline: schema, naming, provider options (CI-friendly)
frontierlm configs sync              # into Postgres: new/changed → new version, unchanged → skipped
```

`docker compose up` syncs the folder automatically. Configs can also be created from the **Configs** page
(YAML editor with live validation) or `POST /api/v1/inference-configs`. See `configs/inference/README.md`
for the format and every provider option.

## Dataset imports

**Datasets → Import dataset** brings in any dataset. Sources: uploaded files (CSV, TSV, JSON, JSONL, Parquet, XLSX, or a ZIP with data files plus media), Hugging Face (searchable, pinned to a commit SHA), a public URL, or a sample of an existing dataset version.

1. **Inspect.** The source is profiled: nested fields, types, null rates and examples. A mapping is suggested, covering task type, ID, question, choices (including `A`–`D` columns), answer, split from file or sheet names, and media fields.
2. **Map.** Each canonical field (`external_id`, `split`, `subset`, `category`, `input.*`, `reference.*`, `metadata.*`) gets a source: a field path, several fields combined, a template, or a constant. Whitelisted transforms (`strip`, `index_to_letter`, `regex_extract`, `map_values`, …) can be applied, and defaults can be set. Unmapped fields are kept in `metadata` or dropped.
3. **Preview.** The recipe runs on sample rows, showing the exact canonical records and validation issues.
4. **Sample (optional).** Choose a count or a percentage, random or deterministic sampling, and optional stratification by split, subset or category.
   - **Deterministic:** each row is ranked by `sha256(seed:external_id)` (default seed `42`). The same file with the same settings always yields the same rows.
   - **Random:** draws a fresh seed and records it, so the sample stays reproducible.
5. **Create.** A worker on the `ingest` queue streams the source in two passes (validate → spool, then write the selected rows) and stores:
   - samples in Postgres;
   - Parquet shards, `manifest.json` (source, revision, file hashes, recipe, sampling and seed, validation policy), `selected_ids` and the report in object storage;
   - media content-addressed under `assets/`.

   Each import creates an immutable, checksummed dataset version; identical content reuses the existing version. Imports report live progress. They can be cancelled, are retried on transient errors, and are recovered if a worker dies.

Every task type has a generic prompt (`generic-*`) and a default evaluator:

| Task type | Default evaluator |
|---|---|
| `multiple_choice` | `mcq_letter` |
| `math` | `numeric_match` |
| Other task types | `exact_match` (final-answer extraction plus normalization) |

So any imported dataset can be benchmarked immediately. API reference: `/api/v1/imports` (see `/docs`).
