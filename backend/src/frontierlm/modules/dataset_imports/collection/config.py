"""The user-editable plan for a ZIP collection import (stored on the import as ``collection``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CollectionFile(_Strict):
    path: str  # archive path of a JSONL file
    split: str = Field(min_length=1, max_length=50, pattern=r"^[a-z0-9][a-z0-9_\-.]*$")
    subset: str | None = Field(None, max_length=100)
    include: bool = True


class PathAlias(_Strict):
    """Rewrite references that start with ``source`` to archive paths starting with ``target``."""

    source: str = Field(min_length=1, max_length=1000)
    target: str = Field("", max_length=1000)


class ResolverSettings(_Strict):
    aliases: list[PathAlias] = Field(default_factory=list)
    auto_prefix: bool = True  # apply auto-detected prefix rules
    case_sensitive: bool = True
    allow_filename: bool = False  # match by file name alone (off: paths must match)


class CollectionDataset(_Strict):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=80)
    name: str = Field(min_length=1, max_length=200)
    root: str = ""  # archive folder that holds this dataset ('' = archive root)
    include: bool = True
    files: list[CollectionFile]
    asset_fields: list[str] = Field(default_factory=list)
    manual: dict[str, str] = Field(default_factory=dict)  # reference → archive path, pinned by the user
    mapping: dict[str, Any] | None = None  # MappingSpec; validated when the import starts
    slug: str | None = Field(None, max_length=100, pattern=r"^[a-z0-9][a-z0-9-]*$")
    description: str = ""

    @field_validator("root")
    @classmethod
    def _root(cls, v: str) -> str:
        return v.strip("/")


class CollectionConfig(_Strict):
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(None, max_length=100, pattern=r"^[a-z0-9][a-z0-9-]*$")
    datasets: list[CollectionDataset]
    resolver: ResolverSettings = Field(default_factory=ResolverSettings)
    include_unreferenced: bool = True  # store files no record points to (kept and reported)

    @model_validator(mode="after")
    def _consistent(self) -> CollectionConfig:
        if len([d for d in self.datasets if d.include]) > 1:
            raise ValueError("a ZIP imports as one dataset: include a single dataset")
        keys = [d.key for d in self.datasets]
        if len(keys) != len(set(keys)):
            raise ValueError("dataset keys must be unique")
        owner: dict[str, str] = {}
        for d in self.datasets:
            if not d.include:
                continue
            for f in d.files:
                if f.include and f.path in owner:
                    raise ValueError(f"{f.path} is assigned to both '{owner[f.path]}' and '{d.key}'")
                owner[f.path] = d.key
        if not any(d.include and any(f.include for f in d.files) for d in self.datasets):
            raise ValueError("include at least one dataset with at least one file")
        return self

    def included(self) -> list[CollectionDataset]:
        return [d for d in self.datasets if d.include and any(f.include for f in d.files)]
