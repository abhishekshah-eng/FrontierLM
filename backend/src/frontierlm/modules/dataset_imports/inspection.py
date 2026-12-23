"""Schema profiling of sample rows and a suggested mapping recipe."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from frontierlm.modules.dataset_imports.assets import looks_like_asset_ref
from frontierlm.modules.dataset_imports.domain import TaskType
from frontierlm.modules.dataset_imports.normalizer import is_binary, jsonable

MAX_DEPTH = 3
MAX_DISTINCT = 500
EXAMPLE_CHARS = 160


def _type_of(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if is_binary(v):
        return "binary"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "object"
    return "string"


@dataclass
class FieldProfile:
    path: str
    depth: int
    types: Counter[str] = field(default_factory=Counter)
    present: int = 0
    nulls: int = 0
    distinct: set[str] = field(default_factory=set)
    distinct_capped: bool = False
    examples: list[Any] = field(default_factory=list)
    text_lengths: list[int] = field(default_factory=list)
    list_lengths: list[int] = field(default_factory=list)
    list_item_types: Counter[str] = field(default_factory=Counter)
    int_values: list[int] = field(default_factory=list)
    asset_like: int = 0

    def observe(self, v: Any) -> None:
        self.present += 1
        t = _type_of(v)
        self.types[t] += 1
        if t == "null" or v == "":
            self.nulls += 1
            return
        if t == "binary" or (
            t == "object" and isinstance(v.get("src"), str) and looks_like_asset_ref(v["src"])
        ):
            self.asset_like += 1
        elif t == "string":
            self.text_lengths.append(len(v))
            if looks_like_asset_ref(v):
                self.asset_like += 1
            if v.strip().lstrip("-").isdigit() and len(v) < 10:
                self.int_values.append(int(v))
        elif t == "integer":
            self.int_values.append(v)
        elif t == "list":
            self.list_lengths.append(len(v))
            for item in v[:20]:
                self.list_item_types[_type_of(item)] += 1
                if (isinstance(item, str) and looks_like_asset_ref(item)) or is_binary(item):
                    self.asset_like += 1
        if t not in ("object", "list", "binary"):
            if len(self.distinct) < MAX_DISTINCT:
                self.distinct.add(str(v)[:200])
            else:
                self.distinct_capped = True
        if len(self.examples) < 3 and t != "object":
            ex = jsonable(v)
            if isinstance(ex, str) and len(ex) > EXAMPLE_CHARS:
                ex = ex[:EXAMPLE_CHARS] + "…"
            if isinstance(ex, list):
                ex = [(x[:60] + "…") if isinstance(x, str) and len(x) > 60 else x for x in ex[:6]]
            if ex not in self.examples:
                self.examples.append(ex)

    @property
    def primary_type(self) -> str:
        counts = Counter({k: v for k, v in self.types.items() if k != "null"})
        return counts.most_common(1)[0][0] if counts else "null"

    def to_dict(self, total_rows: int, role: str | None) -> dict[str, Any]:
        non_null = max(self.present - self.nulls, 0)
        return {
            "path": self.path,
            "depth": self.depth,
            "type": self.primary_type,
            "types": dict(self.types),
            "item_type": self.list_item_types.most_common(1)[0][0] if self.list_item_types else None,
            "null_percent": round(100 * (1 - non_null / total_rows), 1) if total_rows else 0.0,
            "distinct": len(self.distinct),
            "distinct_capped": self.distinct_capped,
            "avg_length": round(sum(self.text_lengths) / len(self.text_lengths))
            if self.text_lengths
            else None,
            "list_length": [min(self.list_lengths), max(self.list_lengths)] if self.list_lengths else None,
            "examples": self.examples,
            "role": role,
        }


def profile_rows(rows: list[dict[str, Any]]) -> dict[str, FieldProfile]:
    fields: dict[str, FieldProfile] = {}

    def visit(path: str, value: Any, depth: int) -> None:
        prof = fields.get(path)
        if prof is None:
            prof = fields[path] = FieldProfile(path=path, depth=depth)
        prof.observe(value)
        if depth >= MAX_DEPTH:
            return
        if isinstance(value, dict) and not is_binary(value):
            for k, v in value.items():
                visit(f"{path}.{k}", v, depth + 1)
        elif isinstance(value, list) and value and isinstance(value[0], dict) and not is_binary(value[0]):
            for k, v in value[0].items():
                visit(f"{path}[0].{k}", v, depth + 1)

    for row in rows:
        for k, v in row.items():
            visit(str(k), v, 0)
    return fields


# ---- role detection --------------------------------------------------------------------------
_NAME_ROLES: list[tuple[str, re.Pattern[str]]] = [
    (
        "id",
        re.compile(
            r"^(id|_id|uid|uuid|qid|idx|index|question_id|example_id|sample_id|item_id|problem_id|task_id)$"
        ),
    ),
    ("split", re.compile(r"^(split|partition|fold|subset_split)$")),
    ("choices", re.compile(r"^(choices|options|candidates|endings|answers_list|choice_list|mc_options)$")),
    (
        "answer",
        re.compile(
            r"^(answer|answers|label|labels|target|gold|correct|correct_answer|answer_key|answerkey|answer_idx|answer_index|solution|output|ground_truth|expected|reference)$"
        ),
    ),
    (
        "question",
        re.compile(r"^(question|prompt|query|problem|instruction|input|question_text|stem|goal|ctx)$"),
    ),
    ("text", re.compile(r"^(text|sentence|content|document|passage|review|body|premise|tweet|comment)$")),
    ("subset", re.compile(r"^(subject|topic|domain|task|config|subcategory|sub_category|source)$")),
    ("category", re.compile(r"^(category|type|genre|area|field|discipline|level|difficulty)$")),
    ("choice_column", re.compile(r"^(option_?|opt_?|choice_?|op)?([a-e]|[1-5])$")),
]


def detect_role(prof: FieldProfile, total: int) -> str | None:
    leaf = prof.path.split(".")[-1].split("[")[0].lower().replace(" ", "_").replace("-", "_")
    t = prof.primary_type
    if prof.asset_like and prof.asset_like >= max(1, (prof.present - prof.nulls) // 2):
        return "asset"
    for role, pattern in _NAME_ROLES:
        if pattern.match(leaf):
            if role == "choices" and t != "list":
                continue
            if role == "choice_column" and t not in ("string", "integer", "number"):
                continue
            return role
    if (
        t == "list"
        and prof.list_item_types.get("string")
        and prof.list_lengths
        and min(prof.list_lengths) >= 2
        and max(prof.list_lengths) <= 26
    ):
        return "choices"
    if t == "string" and prof.text_lengths and sum(prof.text_lengths) / len(prof.text_lengths) > 80:
        return "long_text"
    return None


def describe_schema(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    profiles = profile_rows(rows)
    total = len(rows)
    return [p.to_dict(total, detect_role(p, total)) for p in profiles.values()]


# ---- mapping suggestion ------------------------------------------------------------------------
def _pick(fields: list[dict[str, Any]], role: str, depth0: bool = True) -> dict[str, Any] | None:
    cands = [f for f in fields if f["role"] == role and (f["depth"] == 0 or not depth0)]
    return min(cands, key=lambda f: (f["null_percent"], f["depth"])) if cands else None


def _fm(
    target: str, path: str, transforms: list[dict[str, Any]] | None = None, **source: Any
) -> dict[str, Any]:
    src = source if source else {"kind": "path", "path": path}
    return {"target": target, "source": src, "transforms": transforms or [], "default": None}


def suggest_mapping(schema: list[dict[str, Any]], split_hints: list[str | None]) -> dict[str, Any]:
    """A draft recipe plus human-readable notes on how it was inferred."""
    fields = [f for f in schema if f["type"] != "null"]
    notes: list[str] = []
    mapping: list[dict[str, Any]] = []

    ident = _pick(fields, "id")
    explicit_question = _pick(fields, "question")
    text = _pick(fields, "text")
    question = explicit_question or text or _pick(fields, "long_text")
    choices = _pick(fields, "choices")
    choice_cols = sorted(
        (f for f in fields if f["role"] == "choice_column" and f["depth"] == 0),
        key=lambda f: f["path"].lower()[-1],
    )
    answer = _pick(fields, "answer")
    assets = [f for f in fields if f["role"] == "asset"]
    subset = _pick(fields, "subset")
    category = _pick(fields, "category")
    split_col = _pick(fields, "split")

    if choices or len(choice_cols) >= 2:
        task = TaskType.MULTIPLE_CHOICE
    elif assets and question and answer:
        task = TaskType.MULTIMODAL_QA
    elif (
        text
        and answer
        and answer["distinct"] <= 50
        and not answer["distinct_capped"]
        and not explicit_question
    ):
        task = TaskType.CLASSIFICATION
    elif question and answer:
        examples = " ".join(str(e) for e in answer["examples"])
        task = (
            TaskType.MATH
            if ("####" in examples or "\\boxed" in examples or (answer["path"].lower() in ("solution",)))
            else TaskType.SHORT_ANSWER
        )
    else:
        task = TaskType.GENERATION
    notes.append(f"Task looks like {task.value.replace('_', ' ')}.")

    if ident:
        mapping.append(_fm("external_id", ident["path"]))
        notes.append(f"'{ident['path']}' used as the record ID.")
    else:
        notes.append("No ID column found — IDs will be generated as <split>:<row number>.")
    if split_col:
        mapping.append(_fm("split", split_col["path"], [{"op": "lower", "args": {}}]))
    elif any(split_hints):
        notes.append(
            "Splits taken from file names: " + ", ".join(sorted({h for h in split_hints if h})) + "."
        )
    if subset:
        mapping.append(_fm("subset", subset["path"]))
    if category and category is not subset:
        mapping.append(_fm("category", category["path"]))

    if task == TaskType.CLASSIFICATION:
        assert text is not None and answer is not None
        mapping += [_fm("input.text", text["path"]), _fm("reference.label", answer["path"])]
    elif task == TaskType.GENERATION:
        if question:
            mapping.append(_fm("input.prompt", question["path"]))
        else:
            notes.append("No prompt/question column detected — map input.prompt manually.")
    else:
        if question:
            mapping.append(_fm("input.question", question["path"]))
        else:
            notes.append("No question column detected — map input.question manually.")
        if task == TaskType.MULTIPLE_CHOICE:
            if choices:
                mapping.append(_fm("input.choices", choices["path"]))
            else:
                mapping.append(
                    _fm("input.choices", "", kind="combine", paths=[c["path"] for c in choice_cols])
                )
                notes.append(
                    "Options combined from columns " + ", ".join(c["path"] for c in choice_cols) + "."
                )
        if answer:
            transforms: list[dict[str, Any]] = []
            if answer["type"] == "list":
                transforms.append({"op": "first", "args": {}})
            ints = [
                e for e in answer["examples"] if isinstance(e, int) or (isinstance(e, str) and e.isdigit())
            ]
            n = (choices or {}).get("list_length") or [len(choice_cols)] * 2
            if (
                task == TaskType.MULTIPLE_CHOICE
                and ints
                and all(1 <= int(e) <= (n[1] or 26) for e in ints)
                and "0" not in {str(e) for e in ints}
            ) and answer["distinct"] >= (n[1] or 0):  # values look 1-based
                transforms.append({"op": "index_to_letter", "args": {"base": 1}})
                notes.append("Answer values look 1-based; converted with index_to_letter(base=1).")
            if task == TaskType.MATH:
                ex = " ".join(str(e) for e in answer["examples"])
                if "####" in ex:
                    transforms.append({"op": "regex_extract", "args": {"pattern": r"####\s*(.+?)\s*$"}})
                    notes.append("Final answers extracted after '####'.")
                elif "\\boxed" in ex:
                    transforms.append({"op": "regex_extract", "args": {"pattern": r"\\boxed\{(.+)\}"}})
                    notes.append("Final answers extracted from \\boxed{…}.")
            mapping.append(_fm("reference.answer", answer["path"], transforms))
        else:
            notes.append("No answer column detected — map reference.answer manually.")

    asset_maps = [{"path": a["path"], "kind": "auto", "role": "input", "resolve": "auto"} for a in assets]
    if assets:
        notes.append("Media fields detected: " + ", ".join(a["path"] for a in assets) + ".")

    return {
        "mapping": {
            "task_type": task.value,
            "fields": mapping,
            "assets": asset_maps,
            "unmapped": "metadata",
            "default_split": "test",
        },
        "notes": notes,
    }
