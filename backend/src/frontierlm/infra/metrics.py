"""Prometheus metrics (scraped from the API at /metrics and from workers on WORKER_METRICS_PORT)."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

JOBS_TOTAL = Counter("frontierlm_inference_jobs_total", "Inference jobs finished", ["adapter", "status"])
PROVIDER_ERRORS = Counter(
    "frontierlm_provider_errors_total", "Failed provider calls by error code", ["adapter", "code"]
)
PROVIDER_LATENCY = Histogram(
    "frontierlm_provider_latency_seconds",
    "Provider call latency",
    ["adapter"],
    buckets=(0.25, 0.5, 1, 2, 4, 8, 16, 32, 64, 128),
)
TOKENS = Counter("frontierlm_tokens_total", "Tokens processed", ["adapter", "kind"])
RUNS_PAUSED = Counter("frontierlm_runs_auto_paused_total", "Runs auto-paused after a fatal error", ["code"])
WORKER_INFLIGHT = Gauge("frontierlm_worker_inflight_jobs", "Jobs currently executing", ["queue"])
