"""Validate a spec against the model it targets: capabilities + each adapter's option schema."""

from __future__ import annotations

from pydantic import ValidationError as PydanticValidationError

from frontierlm.modules.inference.adapters import ADAPTERS
from frontierlm.modules.inference_configs.domain import InferenceConfigSpec
from frontierlm.modules.registry.capabilities import ModelCapabilities


def validate_provider_options(spec: InferenceConfigSpec) -> tuple[InferenceConfigSpec, list[str]]:
    """Schema-level checks that need no database. Returns the spec with normalized options."""
    errors: list[str] = []
    normalized: dict[str, dict] = {}
    for adapter_name, options in spec.provider_options.items():
        adapter = ADAPTERS.get(adapter_name)
        if adapter is None:
            errors.append(
                f"provider_options.{adapter_name}: unknown adapter (available: {', '.join(ADAPTERS)})"
            )
            continue
        try:
            parsed = adapter.options_model.model_validate(options or {})
        except PydanticValidationError as exc:
            for e in exc.errors():
                loc = ".".join(str(p) for p in e["loc"])
                errors.append(
                    f"provider_options.{adapter_name}.{loc}: {e['msg'].removeprefix('Value error, ')}"
                )
            continue
        normalized[adapter_name] = parsed.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    return spec.model_copy(update={"provider_options": normalized}), errors


def validate_against_capabilities(spec: InferenceConfigSpec, caps: ModelCapabilities) -> list[str]:
    errors: list[str] = []
    gen = spec.generation
    if caps.max_output_tokens and gen.max_output_tokens > caps.max_output_tokens:
        errors.append(f"generation.max_output_tokens: model allows at most {caps.max_output_tokens}")
    if gen.temperature is not None and not caps.supports_temperature:
        errors.append("generation.temperature: this model does not accept a temperature")
    if gen.seed is not None and not caps.supports_seed:
        errors.append("generation.seed: this model does not accept a seed")
    for adapter_name, options in spec.provider_options.items():
        parsed = ADAPTERS[adapter_name].options_model.model_validate(options)
        errors += [f"provider_options.{adapter_name}: {e}" for e in parsed.capability_errors(caps)]
    return errors
