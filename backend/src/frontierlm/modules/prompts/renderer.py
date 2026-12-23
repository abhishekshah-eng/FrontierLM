"""Prompt rendering with a sandboxed Jinja environment.

Templates get the sample's ``input`` fields at top level (e.g. ``question``, ``choices``), plus:
  ``examples`` – few-shot exemplars, each ``{"input": {...}, "reference": {...}}``
  ``letters``  – "ABCDEFGHIJ" for labelling options
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from jinja2 import StrictUndefined, TemplateSyntaxError, meta
from jinja2.sandbox import SandboxedEnvironment

from frontierlm.core.errors import ValidationError

LETTERS = "ABCDEFGHIJ"

_env = SandboxedEnvironment(
    undefined=StrictUndefined, keep_trailing_newline=False, trim_blocks=False, autoescape=False
)


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: str  # system | user | assistant
    content: str

    def to_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


def template_variables(source: str) -> list[str]:
    try:
        ast = _env.parse(source)
    except TemplateSyntaxError as exc:
        raise ValidationError(f"Invalid prompt template: {exc.message} (line {exc.lineno})") from exc
    return sorted(meta.find_undeclared_variables(ast))


def render_messages(
    *,
    system_prompt: str | None,
    user_template: str,
    sample_input: dict[str, Any],
    examples: list[dict[str, Any]] | None = None,
) -> list[ChatMessage]:
    context = {**sample_input, "input": sample_input, "examples": examples or [], "letters": LETTERS}
    try:
        user = _env.from_string(user_template).render(context).strip()
        system = _env.from_string(system_prompt).render(context).strip() if system_prompt else ""
    except Exception as exc:  # undefined variable, sandbox violation, ...
        raise ValidationError(f"Prompt rendering failed: {exc}") from exc
    messages: list[ChatMessage] = []
    if system:
        messages.append(ChatMessage("system", system))
    messages.append(ChatMessage("user", user))
    return messages
