# Architecture notes

Maps the components of *AI Model Benchmarking Platform v4* to code.

| v4 component | Code |
|---|---|
| Dataset management (versioning, object storage + Postgres) | `modules/datasets` · `infra/storage.py` |
| Prompt management (versioned templates, few-shot) | `modules/prompts` |
| Model registry (separate from deployment) | `modules/registry` (models, capabilities, deployments) |
| Inference configuration (versioned YAML per model) | `modules/inference_configs`, `configs/inference/*.yaml` |
| Benchmark experiment manager (config snapshot) | `modules/experiments` (`manifest.py`, `service.py`) |
| Inference orchestration engine (jobs per sample × model, retries, routing) | `modules/inference/orchestrator.py`, `executor.py`, `workers/runner.py` |
| API pathway / GPU pathway | `adapters/gemini.py` / `adapters/openai_compatible.py` (vLLM) |
| Unified inference result store | `inference_results` table (+ `inference_attempts` for failures) |
| Evaluation & scoring pipeline (versioned, re-runnable) | `modules/evaluation` |
| Benchmark history & comparison (rankings, condition differences) | `modules/leaderboard` · frontend Compare page |
| Logging & failure dashboards | structlog JSON with `trace_id/run_id/job_id`, error codes, `/metrics`, run progress API |

## Job lifecycle

```
pending ─dispatch─► queued ─claim(lease)─► running ─┬─► succeeded
                      ▲                             ├─► failed      (permanent error / retries exhausted)
                      └──── run-fatal error ────────┘   (job re-queued, run auto-paused)
```

A run moves `pending → running → evaluating → completed`. The `running → evaluating` step is a single
conditional `UPDATE … WHERE NOT EXISTS (open jobs)`, so exactly one worker enqueues scoring.

## Queues (Redis Streams, consumer group `frontierlm`)

| Stream | Message | Consumer |
|---|---|---|
| `fl:stream:control` | `import_dataset`, `plan_run` | `worker --queues control` |
| `fl:stream:inference` | `{job_id}` | `worker --queues inference` (scale out) |
| `fl:stream:evaluation` | `{evaluation_run_id}` | `worker --queues evaluation` |
