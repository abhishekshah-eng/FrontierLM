"""Application settings, loaded from environment variables (and a local .env file)."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+asyncpg://frontierlm:frontierlm@localhost:5432/frontierlm"
    database_pool_size: int = 10
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_access_key: str = "frontierlm"
    s3_secret_key: SecretStr = SecretStr("frontierlm-secret")
    s3_region: str = "us-east-1"
    s3_bucket: str = "frontierlm"

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://localhost:3000"]
    )

    # Workers
    worker_concurrency: int = 8
    job_lease_seconds: int = 300
    job_max_attempts: int = 6
    stream_reclaim_idle_ms: int = 10 * 60 * 1000
    reconcile_interval_seconds: int = 60

    # Providers
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    provider_timeout_seconds: float = 120.0

    huggingface_endpoint: str = "https://huggingface.co"

    # Dataset imports
    import_max_file_bytes: int = 5 * 1024**3  # per uploaded file
    import_max_archive_bytes: int = 20 * 1024**3  # total uncompressed size of a ZIP
    import_part_bytes: int = 8 * 1024**2  # upload chunk size (S3 multipart part)
    import_max_asset_bytes: int = 100 * 1024**2
    import_workdir: str = "/tmp/frontierlm-imports"
    import_lease_seconds: int = 300
    import_max_attempts: int = 3
    import_concurrency: int = 2  # imports processed at once per worker
    import_allow_private_urls: bool = False  # SSRF guard for URL imports
    huggingface_token: SecretStr | None = Field(  # for gated datasets
        None, validation_alias=AliasChoices("HF_TOKEN", "HUGGINGFACE_TOKEN")
    )

    # YAML inference configs (<model-id>--<variant>.yaml), synced into Postgres.
    inference_configs_dir: str | None = None

    gpu_config_path: str | None = None

    def resolve_configs_dir(self) -> str | None:
        candidates = [self.inference_configs_dir] if self.inference_configs_dir else []
        candidates += ["configs/inference", "../configs/inference"]
        return next((c for c in candidates if os.path.isdir(c)), None)

    def resolve_secret(self, ref: str | None) -> str | None:
        """Resolve a credential reference (an env var name) to its value.

        Deployments store only the *name* of the secret, never the secret itself.
        """
        if not ref:
            return None
        value = os.environ.get(ref)
        if value is None:
            # Fall back to keys defined in .env that pydantic loaded but did not map.
            value = (self.model_extra or {}).get(ref.lower())
        return value or None


@lru_cache
def get_settings() -> Settings:
    return Settings()
