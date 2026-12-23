"""Build the frozen experiment manifest: everything needed to reproduce a result."""

from __future__ import annotations

from typing import Any

import frontierlm
from frontierlm.modules.datasets.models import DatasetVersion
from frontierlm.modules.evaluation.evaluators import get_evaluator
from frontierlm.modules.prompts.models import PromptVersion
from frontierlm.modules.registry.models import Deployment, InferenceConfig, Model

MANIFEST_SCHEMA_VERSION = 1


def run_entry(model: Model, deployment: Deployment, config: InferenceConfig) -> dict[str, Any]:
    return {
        "model": {
            "id": str(model.id),
            "slug": model.slug,
            "display_name": model.display_name,
            "provider": model.provider,
            "model_type": str(model.model_type),
            "input_price_per_mtok": float(model.input_price_per_mtok) if model.input_price_per_mtok else None,
            "output_price_per_mtok": float(model.output_price_per_mtok)
            if model.output_price_per_mtok
            else None,
        },
        "deployment": {
            "id": str(deployment.id),
            "name": deployment.name,
            "pathway": str(deployment.pathway),
            "adapter": deployment.adapter,
            "provider_model_id": deployment.provider_model_id,
            "endpoint_url": deployment.endpoint_url,
            "credential_ref": deployment.credential_ref,  # name only — never the secret
            "rate_limit_rpm": deployment.rate_limit_rpm,
            "max_concurrency": deployment.max_concurrency,
            "settings": deployment.settings,
        },
        "inference_config": {
            "id": str(config.id),
            "name": config.name,
            "checksum": config.checksum,
            "params": config.params,
        },
    }


def build_manifest(
    *,
    dataset_version: DatasetVersion,
    prompt_version: PromptVersion,
    protocol: dict[str, Any],
    runs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    evaluator = get_evaluator(protocol["evaluator"])
    ds = dataset_version.dataset
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "platform_version": frontierlm.__version__,
        "dataset": {
            "slug": ds.slug,
            "name": ds.name,
            "version_id": str(dataset_version.id),
            "version": dataset_version.version,
            "checksum": dataset_version.checksum,
            "source_revision": dataset_version.source_revision,
        },
        "prompt": {
            "slug": prompt_version.template.slug,
            "version_id": str(prompt_version.id),
            "version": prompt_version.version,
            "checksum": prompt_version.checksum,
            "system_prompt": prompt_version.system_prompt,
            "user_template": prompt_version.user_template,
        },
        "protocol": protocol,
        "evaluator": {"name": evaluator.name, "version": evaluator.version},
        "runs": runs,
    }
