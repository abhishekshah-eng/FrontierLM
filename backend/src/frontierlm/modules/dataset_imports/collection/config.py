"""The user-editable plan for a ZIP collection import (stored on the import as ``collection``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CollectionFile(_Strict):
    """A JSONL file. It belongs to the dataset of the folder it sits in, and only to that one."""

    path: str  # archive path of a JSONL file
    split: str = Field(min_length=1, max_length=180)  # the file's name without .jsonl, case kept
    subset: str | None = Field(None, max_length=100)
    include: bool = True

    @field_validator("split")
    @classmethod
    def _split(cls, v: str) -> str:
        v = v.strip()
        if not v or any(c in v for c in "/\\\n\r\t"):
            raise ValueError("a split name can't be blank or contain slashes or line breaks")
        return v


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
    parent: str | None = Field(None, max_length=80)  # key of the dataset folder above this one
    is_root: bool = False  # the collection's top folder: always imported, even without JSONL files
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
        for d in self.datasets:
            if d.parent is not None and d.parent not in keys:
                raise ValueError(f"dataset '{d.key}' has an unknown parent '{d.parent}'")
            if d.is_root and d.parent is not None:
                raise ValueError(f"the root dataset '{d.key}' can't have a parent")
        if sum(d.is_root for d in self.datasets) > 1:
            raise ValueError("a collection has one root dataset")
        if not any(d.include and any(f.include for f in d.files) for d in self.datasets):
            raise ValueError("include at least one dataset with at least one file")
        return self

    def included(self) -> list[CollectionDataset]:
        """Datasets that get records: included, with at least one included JSONL file."""
        return [d for d in self.datasets if d.include and any(f.include for f in d.files)]

    def built(self) -> list[CollectionDataset]:
        """Datasets that are created: the included ones plus the root, which always exists."""
        return [d for d in self.datasets if d.is_root or (d.include and any(f.include for f in d.files))]

    def children(self, key: str) -> list[CollectionDataset]:
        return [d for d in self.datasets if d.parent == key]
