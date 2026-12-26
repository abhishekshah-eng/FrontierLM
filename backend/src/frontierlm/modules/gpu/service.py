from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frontierlm.core.errors import ConflictError, NotFoundError, ValidationError
from frontierlm.core.logging import get_logger
from frontierlm.core.time import utcnow
from frontierlm.db.session import session_scope
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.modules.gpu import ssh
from frontierlm.modules.gpu.checks import MachineCheck, StepResult, validate_workspace
from frontierlm.modules.gpu.config import load_config
from frontierlm.modules.gpu.models import CheckStatus, GpuMachine, MachineCheckRun, MachineStatus
from frontierlm.modules.gpu.schemas import (
    CheckOut,
    GpuSettingsOut,
    HostKeyOut,
    HostKeyTrust,
    HostScan,
    MachineCreate,
    MachineOut,
    MachineUpdate,
)
from frontierlm.modules.registry import credentials
from frontierlm.modules.registry.models import Credential

log = get_logger(__name__)
CREDENTIAL_PROVIDER = "ssh"
STALE_CHECK = timedelta(minutes=15)


def settings_out() -> GpuSettingsOut:
    cfg = load_config()
    return GpuSettingsOut(
        ssh_port=cfg.defaults.ssh_port,
        username=cfg.defaults.username,
        workspace=cfg.defaults.workspace,
        auth_methods=list(cfg.defaults.auth_methods),
        accelerators=[{"id": a.id, "label": a.label, "fallback": a.fallback} for a in cfg.accelerators],  # type: ignore[misc]
        install_methods=[m.model_dump() for m in cfg.install_methods],
    )


def machine_out(m: GpuMachine, hint: str | None = None) -> MachineOut:
    latest = m.checks[0] if "checks" in m.__dict__ and m.checks else None
    out = MachineOut.model_validate({**m.__dict__, "credential_hint": hint, "latest_check": None})
    if latest:
        out.latest_check = CheckOut.model_validate(latest)
    return out


class GpuService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.cfg = load_config()

    async def scan(self, body: HostScan) -> HostKeyOut:
        key = await ssh.fetch_host_key(body.host, body.port, self.cfg.ssh)
        return HostKeyOut(public_key=key.public_key, fingerprint=key.fingerprint, algorithm=key.algorithm)

    async def _hint(self, m: GpuMachine) -> str | None:
        if not m.credential_id:
            return None
        cred = await self.session.get(Credential, m.credential_id)
        return cred.hint if cred else None

    async def out(self, m: GpuMachine) -> MachineOut:
        return machine_out(m, await self._hint(m))

    async def list(self) -> list[MachineOut]:
        rows = (
            await self.session.scalars(
                select(GpuMachine).options(selectinload(GpuMachine.checks)).order_by(GpuMachine.created_at)
            )
        ).all()
        return [await self.out(m) for m in rows]

    async def get(self, machine_id: uuid.UUID) -> GpuMachine:
        m = await self.session.scalar(
            select(GpuMachine).options(selectinload(GpuMachine.checks)).where(GpuMachine.id == machine_id)
        )
        if m is None:
            raise NotFoundError("machine not found")
        return m

    async def create(self, body: MachineCreate) -> GpuMachine:
        if await self.session.scalar(select(GpuMachine.id).where(GpuMachine.name == body.name.strip())):
            raise ConflictError(f"a machine named {body.name!r} already exists")
        workspace = validate_workspace(body.workspace or self.cfg.defaults.workspace)
        private_key, fingerprint = (None, None)
        if body.auth_method == "key":
            private_key, fingerprint = ssh.normalize_private_key(body.private_key or "", body.passphrase)
        target = ssh.Target(body.host, body.port, body.username, body.host_key, private_key, body.password)
        async with ssh.connect(target, self.cfg.ssh) as conn:  # login must work before anything is saved
            probe = await ssh.run(conn, "echo frontierlm-ok", self.cfg.ssh.command_timeout_seconds)
            if "frontierlm-ok" not in probe.stdout:
                raise ValidationError(f"logged in, but couldn't run a command: {probe.reason()}")

        secret = private_key if body.auth_method == "key" else body.password
        assert secret
        cred = Credential(
            provider=CREDENTIAL_PROVIDER,
            ciphertext=await credentials.encrypt(secret),
            hint="SSH key" if body.auth_method == "key" else "Password",
        )
        self.session.add(cred)
        await self.session.flush()
        m = GpuMachine(
            name=body.name.strip(),
            host=body.host,
            port=body.port,
            username=body.username,
            auth_method=body.auth_method,
            credential_id=cred.id,
            key_fingerprint=fingerprint,
            host_key=body.host_key,
            host_key_fingerprint=ssh.asyncssh.import_public_key(body.host_key).get_fingerprint("sha256"),
            workspace=workspace,
        )
        self.session.add(m)
        await self.session.flush()
        await self._queue_check(m)
        return await self.get(m.id)

    async def update(self, machine_id: uuid.UUID, body: MachineUpdate) -> GpuMachine:
        m = await self.get(machine_id)
        if body.name and body.name.strip() != m.name:
            if await self.session.scalar(select(GpuMachine.id).where(GpuMachine.name == body.name.strip())):
                raise ConflictError(f"a machine named {body.name!r} already exists")
            m.name = body.name.strip()
        if body.workspace and body.workspace != m.workspace:
            m.workspace = validate_workspace(body.workspace)
        await self.session.commit()
        return await self.get(machine_id)

    async def trust_host_key(self, machine_id: uuid.UUID, body: HostKeyTrust) -> GpuMachine:
        """Replaces the pinned host key after a rebuild, once a login with it succeeds."""
        m = await self.get(machine_id)
        cred = await self.session.get(Credential, m.credential_id) if m.credential_id else None
        secret = await credentials.decrypt(cred.ciphertext) if cred else None
        target = ssh.Target(
            m.host,
            m.port,
            m.username,
            body.host_key,
            secret if m.auth_method == "key" else None,
            secret if m.auth_method == "password" else None,
        )
        async with ssh.connect(target, self.cfg.ssh) as conn:
            probe = await ssh.run(conn, "echo frontierlm-ok", self.cfg.ssh.command_timeout_seconds)
            if "frontierlm-ok" not in probe.stdout:
                raise ValidationError(f"logged in, but couldn't run a command: {probe.reason()}")
        m.host_key = body.host_key
        m.host_key_fingerprint = ssh.asyncssh.import_public_key(body.host_key).get_fingerprint("sha256")
        await self._queue_check(m)
        return await self.get(machine_id)

    async def delete(self, machine_id: uuid.UUID) -> None:
        m = await self.get(machine_id)
        cred_id = m.credential_id
        await self.session.delete(m)
        if cred_id:
            cred = await self.session.get(Credential, cred_id)
            if cred:
                await self.session.delete(cred)
        await self.session.commit()

    async def recheck(self, machine_id: uuid.UUID) -> MachineCheckRun:
        m = await self.get(machine_id)
        latest = m.checks[0] if m.checks else None
        if latest and latest.status in (CheckStatus.QUEUED, CheckStatus.RUNNING):
            if utcnow() - latest.created_at < STALE_CHECK:
                return latest
            latest.status, latest.error = CheckStatus.FAILED, "abandoned: no worker picked it up"
        return await self._queue_check(m)

    async def get_check(self, check_id: uuid.UUID) -> MachineCheckRun:
        check = await self.session.get(MachineCheckRun, check_id)
        if check is None:
            raise NotFoundError("check not found")
        return check

    async def _queue_check(self, m: GpuMachine) -> MachineCheckRun:
        check = MachineCheckRun(machine_id=m.id)
        self.session.add(check)
        m.status = MachineStatus.CHECKING
        await self.session.commit()  # the worker must see the row before the message
        await get_queue(Queue.GPU).publish({"type": "machine_check", "check_id": str(check.id)})
        return check


async def _save_step(check_id: uuid.UUID, step: StepResult, steps: list[dict[str, Any]]) -> None:
    steps.append({k: v for k, v in step.__dict__.items()})
    async with session_scope() as session:
        check = await session.get(MachineCheckRun, check_id)
        if check:
            check.steps = list(steps)


async def run_machine_check(check_id: uuid.UUID) -> None:
    cfg = load_config()
    async with session_scope() as session:
        check = await session.get(MachineCheckRun, check_id)
        if check is None or check.status not in (CheckStatus.QUEUED, CheckStatus.RUNNING):
            return
        m = await session.get(GpuMachine, check.machine_id)
        if m is None:
            return
        check.status, check.started_at, check.steps = CheckStatus.RUNNING, utcnow(), []
        cred = await session.get(Credential, m.credential_id) if m.credential_id else None
        secret = await credentials.decrypt(cred.ciphertext) if cred else None
        target = ssh.Target(
            m.host,
            m.port,
            m.username,
            m.host_key,
            secret if m.auth_method == "key" else None,
            secret if m.auth_method == "password" else None,
        )
        workspace = m.workspace

    steps: list[dict[str, Any]] = []
    report, error = None, None
    try:
        async with ssh.connect(target, cfg.ssh) as conn:
            timeout = cfg.ssh.command_timeout_seconds

            async def runner(command: str) -> ssh.Output:
                return await ssh.run(conn, command, timeout)

            report = await MachineCheck(runner, cfg, workspace).run_all(
                on_step=lambda s: _save_step(check_id, s, steps)
            )
    except ValidationError as exc:
        error = exc.message
    except Exception as exc:
        log.exception("gpu.machine_check_failed", check_id=str(check_id))
        error = f"check failed: {exc.__class__.__name__}"

    async with session_scope() as session:
        check = await session.get(MachineCheckRun, check_id)
        m = await session.get(GpuMachine, check.machine_id) if check else None
        if check is None or m is None:
            return
        check.finished_at = utcnow()
        m.last_checked_at = check.finished_at
        if report is None:
            check.status, check.error = CheckStatus.FAILED, error
            m.status = MachineStatus.UNREACHABLE
        else:
            check.status, check.result = CheckStatus.COMPLETED, report.status
            check.steps = report.as_dict()["steps"]
            m.status, m.facts = MachineStatus(report.status), report.facts
    log.info("gpu.machine_checked", check_id=str(check_id), result=report.status if report else "unreachable")
