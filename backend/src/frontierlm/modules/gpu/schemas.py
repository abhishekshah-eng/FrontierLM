from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from frontierlm.core.schemas import ORMModel

_HOST = re.compile(r"^[A-Za-z0-9.\-:\[\]_]+$")


class HostScan(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        v = v.strip()
        if not _HOST.match(v):
            raise ValueError("enter a hostname or IP address")
        return v


class HostKeyOut(BaseModel):
    public_key: str
    fingerprint: str
    algorithm: str


class MachineCreate(HostScan):
    name: str = Field(min_length=1, max_length=100)
    username: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._][A-Za-z0-9._-]*$")
    auth_method: Literal["key", "password"]
    private_key: str | None = Field(None, max_length=20_000)
    passphrase: str | None = Field(None, max_length=1_000)
    password: str | None = Field(None, max_length=1_000)
    host_key: str = Field(min_length=20, max_length=20_000)
    workspace: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _secret(self) -> MachineCreate:
        if self.auth_method == "key" and not (self.private_key or "").strip():
            raise ValueError("paste the SSH private key")
        if self.auth_method == "password" and not self.password:
            raise ValueError("enter the password")
        return self


class HostKeyTrust(BaseModel):
    host_key: str = Field(min_length=20, max_length=20_000)


class MachineUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    workspace: str | None = Field(None, max_length=500)


class CheckOut(ORMModel):
    id: uuid.UUID
    machine_id: uuid.UUID
    status: str
    result: str | None
    steps: list[dict[str, Any]]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class MachineOut(ORMModel):
    id: uuid.UUID
    name: str
    host: str
    port: int
    username: str
    auth_method: str
    credential_hint: str | None
    key_fingerprint: str | None
    host_key_fingerprint: str
    workspace: str
    status: str
    facts: dict[str, Any]
    last_checked_at: datetime | None
    created_at: datetime
    latest_check: CheckOut | None = None


class AcceleratorInfo(BaseModel):
    id: str
    label: str
    fallback: bool


class GpuSettingsOut(BaseModel):
    ssh_port: int
    username: str
    workspace: str
    auth_methods: list[str]
    accelerators: list[AcceleratorInfo]
    install_methods: list[dict[str, Any]]


class InstallCreate(BaseModel):
    method: str = Field(min_length=1, max_length=16)
    version: str = Field(min_length=1, max_length=128)


class InstallOut(ORMModel):
    id: uuid.UUID
    machine_id: uuid.UUID
    method: str
    accelerator: str
    version: str
    target: str
    status: str
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class InstallDetail(InstallOut):
    log: str


class PublishedVersion(BaseModel):
    version: str
    tag: str
    published: str | None = None


class InstallMethodOption(BaseModel):
    id: str
    label: str
    available: bool
    missing: list[str]
    recommended: bool
    target: str | None = None
    versions: list[PublishedVersion] = Field(default_factory=list)
    versions_error: str | None = None


class InstallOptions(BaseModel):
    accelerator: dict[str, str]
    methods: list[InstallMethodOption]


class HubRef(BaseModel):
    repo_id: str = Field(min_length=3, max_length=200)
    revision: str = Field("main", max_length=100)


class FolderRef(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


class HfTokenIn(BaseModel):
    token: str = Field(min_length=8, max_length=500)


class MachineModelOut(ORMModel):
    id: uuid.UUID
    machine_id: uuid.UUID
    source: str
    repo_id: str | None
    revision: str | None
    commit_sha: str | None
    path: str
    status: str
    total_bytes: int | None
    done_bytes: int | None
    info: dict[str, Any]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class MachineModelDetail(MachineModelOut):
    files: list[dict[str, Any]]
    config: dict[str, Any] | None
    log: str
