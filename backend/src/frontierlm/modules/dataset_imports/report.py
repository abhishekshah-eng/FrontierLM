"""Collects validation issues during an import into a bounded, readable report."""

from __future__ import annotations

from collections import Counter
from typing import Any

from frontierlm.modules.dataset_imports.normalizer import ISSUE_LABELS, Issue

MAX_EXAMPLES_PER_CODE = 25


class IssueCollector:
    def __init__(self) -> None:
        self.by_code: Counter[str] = Counter()
        self.by_field: Counter[str] = Counter()
        self.examples: dict[str, list[dict[str, Any]]] = {}
        self.invalid_records = 0

    def add(self, issues: list[Issue], file: str, row: int, *, record_invalid: bool = True) -> None:
        if record_invalid:
            self.invalid_records += 1
        for i in issues:
            self.by_code[i.code] += 1
            if i.field:
                self.by_field[i.field] += 1
            ex = self.examples.setdefault(i.code, [])
            if len(ex) < MAX_EXAMPLES_PER_CODE:
                ex.append({"file": file, "row": row, "field": i.field, "message": i.message})

    def summary(self) -> dict[str, Any]:
        return {
            "invalid_records": self.invalid_records,
            "issues": [
                {
                    "code": code,
                    "label": ISSUE_LABELS.get(code, code),
                    "count": n,
                    "examples": self.examples.get(code, []),
                }
                for code, n in self.by_code.most_common()
            ],
            "by_field": dict(self.by_field.most_common(20)),
        }
