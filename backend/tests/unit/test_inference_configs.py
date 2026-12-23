import pytest

from frontierlm.modules.inference_configs.parser import ConfigError, parse_spec
from frontierlm.modules.inference_configs.service import validate_file_name
from frontierlm.modules.inference_configs.validation import (
    validate_against_capabilities,
    validate_provider_options,
)
from frontierlm.modules.registry.capabilities import ModelCapabilities

VALID = """
id: gemini-2.5-flash--thinking-low
model: gemini-2.5-flash
name: Thinking low
generation:
  temperature: 0
  max_output_tokens: 4096
provider_options:
  gemini:
    thinking_budget: 1024
"""

FLASH = ModelCapabilities(
    thinking="optional", thinking_control="budget", thinking_budget_range=(1, 24576), max_output_tokens=65536
)
PRO = ModelCapabilities(
    thinking="required",
    thinking_control="budget",
    thinking_budget_range=(128, 32768),
    max_output_tokens=65536,
)
NO_THINKING = ModelCapabilities(thinking="none", max_output_tokens=8192)


def _spec(text: str = VALID):
    spec, errors = validate_provider_options(parse_spec(text))
    assert errors == []
    return spec


def test_parses_valid_config_and_normalizes_options() -> None:
    spec = _spec()
    assert spec.variant == "thinking-low"
    assert spec.generation.max_output_tokens == 4096
    assert spec.provider_options == {"gemini": {"thinking_budget": 1024}}
    assert validate_against_capabilities(spec, FLASH) == []


def test_checksum_ignores_comments_and_formatting() -> None:
    reformatted = (
        VALID.replace("  temperature: 0", "  temperature: 0.0   # greedy") + "\n# trailing comment\n"
    )
    assert _spec(reformatted).content_checksum() == _spec().content_checksum()
    changed = VALID.replace("1024", "2048")
    assert _spec(changed).content_checksum() != _spec().content_checksum()


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        (
            VALID.replace("id: gemini-2.5-flash--thinking-low", "id: thinking-low"),
            "must start with 'gemini-2.5-flash--'",
        ),
        (VALID.replace("--thinking-low", "--Thinking_Low"), "variant"),
        (VALID.replace("name: Thinking low", "name: x\ncolour: blue"), "colour"),
        (VALID.replace("max_output_tokens: 4096", "max_output_tokens: 0"), "max_output_tokens"),
        ("just a string", "YAML mapping"),
        ("id: [unclosed", "YAML syntax error"),
    ],
)
def test_rejects_invalid_documents(text: str, fragment: str) -> None:
    with pytest.raises(ConfigError) as exc:
        parse_spec(text)
    assert any(fragment in e for e in exc.value.errors), exc.value.errors


def test_unknown_adapter_and_unknown_option_are_reported() -> None:
    text = VALID.replace(
        "  gemini:\n    thinking_budget: 1024", "  gemini:\n    thinking_budjet: 1024\n  bogus: {}"
    )
    _, errors = validate_provider_options(parse_spec(text))
    assert any("bogus: unknown adapter" in e for e in errors)
    assert any("thinking_budjet" in e for e in errors)


def test_capabilities_pro_cannot_disable_thinking() -> None:
    spec = _spec(VALID.replace("1024", "0"))
    errors = validate_against_capabilities(spec, PRO)
    assert errors and "cannot be disabled" in errors[0]


def test_capabilities_model_without_thinking_rejects_thinking_options() -> None:
    errors = validate_against_capabilities(_spec(), NO_THINKING)
    assert any("no thinking mode" in e for e in errors)


def test_capabilities_budget_range_and_token_limit() -> None:
    errors = validate_against_capabilities(_spec(VALID.replace("1024", "50")), PRO)
    assert any("between 128 and 32768" in e for e in errors)
    errors = validate_against_capabilities(_spec(VALID.replace("4096", "9000")), NO_THINKING)
    assert any("at most 8192" in e for e in errors)


def test_gemini_rejects_budget_and_level_together() -> None:
    text = VALID.replace("thinking_budget: 1024", "thinking_budget: 1024\n    thinking_level: high")
    _, errors = validate_provider_options(parse_spec(text))
    assert any("not both" in e for e in errors)


def test_file_name_must_match_id() -> None:
    spec = _spec()
    assert validate_file_name("gemini-2.5-flash--thinking-low.yaml", spec) == []
    assert validate_file_name("flash-thinking.yaml", spec)
