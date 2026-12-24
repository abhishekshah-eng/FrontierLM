"""Apply a mapping recipe to one raw record, then check it against its task's shape."""

from __future__ import annotations

import base64
import datetime as dt
import decimal
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from frontierlm.modules.dataset_imports.domain import TASKS, MappingSpec, TaskType
from frontierlm.modules.dataset_imports.paths import MISSING, get_path
from frontierlm.modules.dataset_imports.transforms import LETTERS, TransformError, apply_transforms

MAX_TEXT = 200_000
MAX_LABEL = 100


class IssueCode:
    MISSING_REQUIRED = "missing_required"
    INVALID_VALUE = "invalid_value"
    INVALID_TYPE = "invalid_type"
    TRANSFORM_ERROR = "transform_error"
    DUPLICATE_ID = "duplicate_id"
    DUPLICATE_CONTENT = "duplicate_content"
    MISSING_ASSET = "missing_asset"
    UNSUPPORTED_ASSET = "unsupported_asset"
    ASSET_TOO_LARGE = "asset_too_large"
    UNREADABLE_RECORD = "unreadable_record"


ISSUE_LABELS = {
    IssueCode.MISSING_REQUIRED: "Missing required field",
    IssueCode.INVALID_VALUE: "Invalid value",
    IssueCode.INVALID_TYPE: "Wrong type",
    IssueCode.TRANSFORM_ERROR: "Transform failed",
    IssueCode.DUPLICATE_ID: "Duplicate ID",
    IssueCode.DUPLICATE_CONTENT: "Duplicate content",
    IssueCode.MISSING_ASSET: "Missing asset",
    IssueCode.UNSUPPORTED_ASSET: "Unsupported asset format",
    IssueCode.ASSET_TOO_LARGE: "Asset too large",
    IssueCode.UNREADABLE_RECORD: "Unreadable record",
}


@dataclass(slots=True)
class Issue:
    code: str
    message: str
    field: str | None = None


@dataclass(slots=True)
class RawRecord:
    data: dict[str, Any]
    file: str
    row: int  # 1-based row within its file (or source split)
    split_hint: str | None = None
    extra: dict[str, Any] | None = None  # merged into metadata (e.g. original asset references)
    subset_hint: str | None = None  # e.g. the folder a collection file sits in
    split_exact: bool = False  # the hint is the split as-is (a collection file's name): no field wins


@dataclass(slots=True)
class NormalizedRecord:
    external_id: str | None
    split: str
    subset: str | None
    category: str | None
    input: dict[str, Any]
    reference: dict[str, Any]
    metadata: dict[str, Any]
    asset_refs: list[dict[str, Any]] = field(default_factory=list)
    file: str = ""
    row: int = 0

    def content_key(self) -> bytes:
        # Assets are part of the content: same question about a different image is not a duplicate.
        body = json.dumps(
            [self.input, self.reference, self.asset_refs], sort_keys=True, ensure_ascii=False, default=str
        )
        return hashlib.blake2b(body.encode(), digest_size=12).digest()

    def to_spool(self) -> dict[str, Any]:
        return {
            "external_id": self.external_id,
            "split": self.split,
            "subset": self.subset,
            "category": self.category,
            "input": self.input,
            "reference": self.reference,
            "metadata": self.metadata,
            "asset_refs": self.asset_refs,
            "file": self.file,
            "row": self.row,
        }


def is_binary(v: Any) -> bool:
    return isinstance(v, (bytes, bytearray, memoryview)) or (
        isinstance(v, dict) and "bytes" in v and isinstance(v.get("bytes"), (bytes, bytearray))
    )


def jsonable(v: Any) -> Any:
    """Make a reader value JSON-safe (dates → ISO, Decimal → float, bytes → marker)."""
    if v is None or isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, float):
        return v if v == v and v not in (float("inf"), float("-inf")) else None
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<binary {len(bytes(v))} bytes>"
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [jsonable(x) for x in v]
    return str(v)


def _set(container: dict[str, Any], key: str, value: Any) -> None:
    container[key] = value


def _resolve_source(record: dict[str, Any], src: Any) -> Any:
    if src.kind == "constant":
        return src.value
    if src.kind == "path":
        return get_path(record, src.path)
    if src.kind == "combine":
        values = [get_path(record, p) for p in src.paths]
        present = [v for v in values if v is not MISSING and v is not None]
        return present if present else MISSING
    if src.kind == "template":

        def sub(m: re.Match[str]) -> str:
            v = get_path(record, m.group(1))
            return (
                ""
                if v is MISSING or v is None
                else (v if isinstance(v, str) else json.dumps(jsonable(v), ensure_ascii=False))
            )

        return re.sub(r"\{([^{}]+)\}", sub, src.template or "")
    return MISSING


def _label(v: Any) -> str | None:
    if v is None or v is MISSING:
        return None
    s = str(v).strip()
    return s[:MAX_LABEL] if s else None


def normalize(raw: RawRecord, spec: MappingSpec) -> tuple[NormalizedRecord | None, list[Issue]]:
    issues: list[Issue] = []
    rec = raw.data
    out: dict[str, dict[str, Any]] = {"input": {}, "reference": {}, "metadata": {}}
    scalars: dict[str, Any] = {}

    for fm in spec.fields:
        value = _resolve_source(rec, fm.source)
        if value is MISSING or value is None or value == "":
            if fm.default is not None:
                value = fm.default
            else:
                continue
        try:
            value = apply_transforms(value, fm.transforms)
        except TransformError as exc:
            issues.append(Issue(IssueCode.TRANSFORM_ERROR, str(exc), fm.target))
            continue
        if is_binary(value):
            issues.append(
                Issue(IssueCode.INVALID_TYPE, "binary data in a text field — map it as an asset", fm.target)
            )
            continue
        if fm.target in ("external_id", "split", "subset", "category"):
            scalars[fm.target] = value
        else:
            section, key = fm.target.split(".", 1)
            _set(out[section], key, jsonable(value))

    if spec.unmapped == "metadata":
        used = spec.referenced_roots()
        for k, v in rec.items():
            if k not in used and k not in out["metadata"] and not is_binary(v):
                out["metadata"][k] = jsonable(v)

    asset_refs: list[dict[str, Any]] = []
    for am in spec.assets:
        value = get_path(rec, am.path)
        if value is MISSING or value is None:
            continue
        for item in value if isinstance(value, list) else [value]:
            if item is None:
                continue
            asset_refs.append(
                {
                    "path": am.path,
                    "kind": am.kind,
                    "role": am.role,
                    "resolve": am.resolve,
                    "value": _spool_asset_value(item),
                }
            )

    if raw.split_exact and raw.split_hint:
        split = raw.split_hint[:180]
    else:
        split = (_label(scalars.get("split")) or raw.split_hint or spec.default_split).lower()[:50]
    ext = scalars.get("external_id")
    norm = NormalizedRecord(
        external_id=str(ext).strip()[:200] if ext not in (None, "") else None,
        split=split,
        subset=_label(scalars.get("subset")) or raw.subset_hint,
        category=_label(scalars.get("category")),
        input=out["input"],
        reference=out["reference"],
        metadata=out["metadata"],
        asset_refs=asset_refs,
        file=raw.file,
        row=raw.row,
    )
    issues += check_task_shape(norm, spec.task_type)
    if issues:
        return None, issues
    return norm, issues


def _spool_asset_value(item: Any) -> Any:
    """Asset values must survive a JSON spool: bytes → base64 marker."""
    if isinstance(item, dict) and isinstance(item.get("bytes"), (bytes, bytearray)):
        return {"b64": base64.b64encode(bytes(item["bytes"])).decode(), "path": item.get("path")}
    if isinstance(item, (bytes, bytearray, memoryview)):
        return {"b64": base64.b64encode(bytes(item)).decode()}
    if isinstance(item, dict):
        return jsonable(item)
    return str(item)


def _nonempty(v: Any) -> bool:
    return v not in (None, "", [], {})


def _as_text(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def check_task_shape(rec: NormalizedRecord, task: TaskType) -> list[Issue]:
    """Validate (and canonicalize in place) the fields each task type needs."""
    spec = TASKS[task]
    issues: list[Issue] = []
    for key in spec.required_input:
        if not _nonempty(rec.input.get(key)):
            issues.append(
                Issue(IssueCode.MISSING_REQUIRED, f"input.{key} is required for {spec.label}", f"input.{key}")
            )
    for key in spec.required_reference:
        if not _nonempty(rec.reference.get(key)):
            issues.append(
                Issue(
                    IssueCode.MISSING_REQUIRED,
                    f"reference.{key} is required for {spec.label}",
                    f"reference.{key}",
                )
            )
    if spec.requires_assets and not rec.asset_refs:
        issues.append(Issue(IssueCode.MISSING_ASSET, "multimodal samples need at least one asset", "assets"))
    if issues:
        return issues

    for key in ("question", "text", "prompt"):
        v = rec.input.get(key)
        if v is not None:
            if not isinstance(v, str):
                v = rec.input[key] = _as_text(v)
            if len(v) > MAX_TEXT:
                issues.append(
                    Issue(
                        IssueCode.INVALID_VALUE,
                        f"input.{key} is longer than {MAX_TEXT:,} characters",
                        f"input.{key}",
                    )
                )

    if task == TaskType.MULTIPLE_CHOICE:
        choices = rec.input.get("choices")
        if not isinstance(choices, list):
            return [
                *issues,
                Issue(
                    IssueCode.INVALID_TYPE,
                    "input.choices must be a list (use 'combine' or 'split')",
                    "input.choices",
                ),
            ]
        choices = [_as_text(c).strip() for c in choices]
        if len(choices) < 2 or len(choices) > len(LETTERS) or any(c == "" for c in choices):
            return [
                *issues,
                Issue(
                    IssueCode.INVALID_VALUE,
                    f"input.choices needs 2–26 non-empty options (got {len(choices)})",
                    "input.choices",
                ),
            ]
        rec.input["choices"] = choices
        answer = rec.reference.get("answer")
        letter: str | None = None
        if isinstance(answer, bool):
            letter = None
        elif (
            isinstance(answer, (int, float))
            and float(answer).is_integer()
            and 0 <= int(answer) < len(choices)
        ):
            letter = LETTERS[int(answer)]
        elif isinstance(answer, str):
            a = answer.strip()
            if len(a) == 1 and a.upper() in LETTERS[: len(choices)]:
                letter = a.upper()
            elif a.isdigit() and 0 <= int(a) < len(choices):
                letter = LETTERS[int(a)]
            elif a in choices:
                letter = LETTERS[choices.index(a)]
        if letter is None:
            issues.append(
                Issue(
                    IssueCode.INVALID_VALUE,
                    f"answer {answer!r} is not one of the {len(choices)} options",
                    "reference.answer",
                )
            )
        else:
            rec.reference["answer"] = letter
            rec.reference["answer_index"] = LETTERS.index(letter)
    elif task in (TaskType.SHORT_ANSWER, TaskType.MATH, TaskType.MULTIMODAL_QA):
        rec.reference["answer"] = _as_text(rec.reference["answer"]).strip()
    elif task == TaskType.CLASSIFICATION:
        rec.reference["label"] = _as_text(rec.reference["label"]).strip()
    return issues


class DuplicateTracker:
    """Streaming duplicate detection on IDs and on (input, reference) content."""

    def __init__(self) -> None:
        self.ids: set[str] = set()
        self.content: set[bytes] = set()

    def check(self, rec: NormalizedRecord) -> Issue | None:
        if rec.external_id is not None:
            if rec.external_id in self.ids:
                return Issue(
                    IssueCode.DUPLICATE_ID,
                    f"external_id {rec.external_id!r} appears more than once",
                    "external_id",
                )
            self.ids.add(rec.external_id)
        key = rec.content_key()
        if key in self.content:
            return Issue(IssueCode.DUPLICATE_CONTENT, "same input and reference as an earlier record")
        self.content.add(key)
        return None
