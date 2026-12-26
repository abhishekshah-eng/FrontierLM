"""Loads configs/gpu/machines.yaml."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ValidationError

Severity = Literal["required", "warning", "info"]


class Defaults(BaseModel):
    ssh_port: int = Field(ge=1, le=65535)
    username: str = ""
    workspace: str
    auth_methods: list[Literal["key", "password"]] = Field(min_length=1)


class SshSettings(BaseModel):
    connect_timeout_seconds: float = Field(gt=0)
    command_timeout_seconds: float = Field(gt=0)
    keepalive_seconds: float = Field(ge=0)


class VllmDiscovery(BaseModel):
    python_candidates: list[str] = Field(default_factory=list)
    process_patterns: list[str] = Field(default_factory=list)


class Feature(BaseModel):
    feature: str
    min_compute_capability: float | None = None
    arch_in: list[str] | None = None
    name_contains: list[str] | None = None

    def applies(self, device: dict[str, Any]) -> bool:
        if self.min_compute_capability is not None:
            cc = device.get("compute_capability")
            if not isinstance(cc, int | float) or cc < self.min_compute_capability:
                return False
        if self.arch_in is not None and device.get("arch") not in self.arch_in:
            return False
        if self.name_contains is not None:
            name = str(device.get("name") or "").lower()
            if not any(n.lower() in name for n in self.name_contains):
                return False
        return True


class RuntimeProbe(BaseModel):
    label: str
    command: str
    pattern: str
    min_version: str | None = None


class DockerProbe(BaseModel):
    label: str
    command: str
    match: list[str] = Field(min_length=1)


class AcceleratorInstall(BaseModel):
    docker_image: str | None = None
    tag_filter: str = ""
    tag_pattern: str | None = None  # needs a (?P<version>…) group
    python_package: str | None = None


class Accelerator(BaseModel):
    model_config = {"extra": "forbid"}

    id: str
    label: str
    detect: str
    parser: str
    columns: list[str] | None = None
    memory_unit: Literal["B", "KiB", "MiB", "GiB"] = "MiB"
    arch_command: str | None = None
    runtime: RuntimeProbe | None = None
    docker: DockerProbe | None = None
    docker_images: list[str] = Field(default_factory=list)
    features: list[Feature] = Field(default_factory=list)
    install: AcceleratorInstall = Field(default_factory=AcceleratorInstall)
    fallback: bool = False


class VersionSources(BaseModel):
    dockerhub_tags_url: str
    pypi_url: str
    max_versions: int = Field(20, ge=1)
    cache_seconds: float = Field(600, ge=0)


class InstallCommands(BaseModel):
    command: str
    verify: str
    remove: str


class InstallSettings(BaseModel):
    timeout_seconds: float = Field(gt=0)
    log_max_bytes: int = Field(ge=1000)
    python_version: str
    uv_installer_url: str
    docker: InstallCommands
    python: InstallCommands


class ModelsSettings(BaseModel):
    huggingface_endpoint: str
    search_limit: int = Field(10, ge=1, le=100)
    folder: str
    search_paths: list[str] = Field(default_factory=list)
    search_depth: int = Field(5, ge=1, le=10)
    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    weight_patterns: list[str] = Field(min_length=1)
    prefer_safetensors: bool = True
    verify_checksums: bool = True
    disk_headroom_gb: float = Field(10, ge=0)
    timeout_seconds: float = Field(gt=0)
    progress_seconds: float = Field(2, gt=0)
    download_file: str


class InstallMethod(BaseModel):
    id: str
    label: str
    requires: list[str] = Field(default_factory=list)


class CheckSpec(BaseModel):
    model_config = {"extra": "forbid"}

    id: str
    label: str
    command: str | None = None
    parser: str | None = None
    builtin: bool = False
    severity: Severity = "info"
    fix: str = ""
    min_version: str | None = None
    min_free_gb: float | None = None

    @model_validator(mode="after")
    def _runnable(self) -> CheckSpec:
        if not self.builtin and not (self.command and self.parser):
            raise ValueError(f"check {self.id!r} needs a command and a parser")
        return self


class MachinesConfig(BaseModel):
    defaults: Defaults
    ssh: SshSettings
    accelerators: list[Accelerator] = Field(min_length=1)
    vllm: VllmDiscovery = Field(default_factory=VllmDiscovery)
    versions: VersionSources
    install: InstallSettings
    models: ModelsSettings
    install_methods: list[InstallMethod] = Field(default_factory=list)
    checks: list[CheckSpec] = Field(min_length=1)

    def check(self, check_id: str) -> CheckSpec | None:
        return next((c for c in self.checks if c.id == check_id), None)

    def accelerator(self, accel_id: str) -> Accelerator | None:
        return next((a for a in self.accelerators if a.id == accel_id), None)


def config_path() -> str | None:
    settings = get_settings()
    candidates = [settings.gpu_config_path] if settings.gpu_config_path else []
    if settings.inference_configs_dir:
        candidates.append(
            os.path.join(os.path.dirname(settings.inference_configs_dir), "gpu", "machines.yaml")
        )
    candidates += ["configs/gpu/machines.yaml", "../configs/gpu/machines.yaml"]
    return next((c for c in candidates if c and os.path.isfile(c)), None)


def parse_config(text: str) -> MachinesConfig:
    return MachinesConfig.model_validate(yaml.safe_load(text))


@lru_cache
def load_config() -> MachinesConfig:
    path = config_path()
    if not path:
        raise ValidationError("configs/gpu/machines.yaml wasn't found: set GPU_CONFIG_PATH")
    with open(path, encoding="utf-8") as fh:
        return parse_config(fh.read())
