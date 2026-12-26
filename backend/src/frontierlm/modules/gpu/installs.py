"""Installing vLLM on a machine (Docker image or Python environment), with a live log."""

from __future__ import annotations

import asyncio
import re
import shlex
import time
import uuid
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import ConflictError, InvalidStateError, NotFoundError, ValidationError
from frontierlm.core.logging import get_logger
from frontierlm.core.time import utcnow
from frontierlm.db.session import session_scope
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.modules.gpu import ssh, versions
from frontierlm.modules.gpu.checks import shell_path
from frontierlm.modules.gpu.config import Accelerator, MachinesConfig, load_config
from frontierlm.modules.gpu.models import GpuMachine, InstallStatus, MachineStatus, VllmInstall
from frontierlm.modules.registry import credentials
from frontierlm.modules.registry.models import Credential

log = get_logger(__name__)
_TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ACTIVE = (InstallStatus.QUEUED, InstallStatus.RUNNING, InstallStatus.CANCELLING)
FLUSH_SECONDS = 1.0
STALE_AFTER = timedelta(minutes=3)


def primary_accelerator(cfg: MachinesConfig, facts: dict[str, Any]) -> Accelerator | None:
    families = facts.get("accelerators") or []
    family = next((f for f in families if not f.get("fallback")), families[0] if families else None)
    return cfg.accelerator(family["id"]) if family else None


def env_path(workspace: str, version: str) -> str:
    return f"{workspace.rstrip('/')}/envs/vllm-{version}"


def display_version(accel: Accelerator, tag: str) -> str:
    if accel.install.tag_pattern:
        m = re.match(accel.install.tag_pattern, tag)
        if m:
            return m.group("version")
    return tag


def method_support(cfg: MachinesConfig, m: GpuMachine, accel: Accelerator) -> list[dict[str, Any]]:
    facts = {x["id"]: x for x in m.facts.get("install_methods", [])}
    recommended = m.facts.get("recommended_install")
    out = []
    for method in cfg.install_methods:
        fact = facts.get(method.id, {"available": False, "missing": method.requires})
        missing = list(fact["missing"])
        if method.id == "docker" and not accel.install.docker_image:
            missing.append(f"no vLLM image for {accel.label}")
        if method.id == "python" and not accel.install.python_package:
            missing.append(f"no pip package for {accel.label}: use the Docker image")
        out.append(
            {
                "id": method.id,
                "label": method.label,
                "available": not missing,
                "missing": missing,
                "recommended": method.id == recommended and not missing,
            }
        )
    if not any(x["recommended"] for x in out):
        first = next((x for x in out if x["available"]), None)
        if first:
            first["recommended"] = True
    return out


def render(cfg: MachinesConfig, template: str, m: GpuMachine, inst: VllmInstall, accel: Accelerator) -> str:
    q = shlex.quote
    return template.format(
        workspace=shell_path(m.workspace),
        env=shell_path(inst.target) if inst.method == "python" else "",
        image=q(inst.target),
        version=q(inst.version),
        package=q(accel.install.python_package or ""),
        python_version=q(cfg.install.python_version),
        uv_installer_url=q(cfg.install.uv_installer_url),
    )


def trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return "… earlier output trimmed …\n" + text[-limit:]


async def _target(m: GpuMachine) -> ssh.Target:
    async with session_scope() as session:
        cred = await session.get(Credential, m.credential_id) if m.credential_id else None
        secret = await credentials.decrypt(cred.ciphertext) if cred else None
    return ssh.Target(
        m.host,
        m.port,
        m.username,
        m.host_key,
        secret if m.auth_method == "key" else None,
        secret if m.auth_method == "password" else None,
    )


class InstallService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.cfg = load_config()

    async def machine(self, machine_id: uuid.UUID) -> GpuMachine:
        m = await self.session.get(GpuMachine, machine_id)
        if m is None:
            raise NotFoundError("machine not found")
        return m

    def _accelerator(self, m: GpuMachine) -> Accelerator:
        accel = primary_accelerator(self.cfg, m.facts)
        if accel is None:
            raise InvalidStateError("check the machine first: no accelerator is known yet")
        return accel

    async def options(self, machine_id: uuid.UUID) -> dict[str, Any]:
        m = await self.machine(machine_id)
        accel = self._accelerator(m)
        src = self.cfg.versions
        methods = method_support(self.cfg, m, accel)
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            for method in methods:
                method["versions"], method["versions_error"] = [], None
                try:
                    if method["id"] == "docker":
                        method["target"] = accel.install.docker_image
                        method["versions"] = await versions.cached(
                            f"docker:{accel.id}",
                            src.cache_seconds,
                            lambda: versions.docker_versions(client, src, accel.install),
                        )
                    elif method["id"] == "python" and accel.install.python_package:
                        method["target"] = env_path(m.workspace, "<version>")
                        pkg = accel.install.python_package
                        method["versions"] = await versions.cached(
                            f"pypi:{pkg}",
                            src.cache_seconds,
                            lambda pkg=pkg: versions.pypi_versions(client, src, pkg),
                        )
                except versions.NotListed:
                    method["versions_error"] = "This registry has no version list: type the image tag."
                except httpx.HTTPError as exc:
                    method["versions_error"] = (
                        f"Couldn't load published versions ({exc.__class__.__name__}): type one."
                    )
        return {"accelerator": {"id": accel.id, "label": accel.label}, "methods": methods}

    async def list(self, machine_id: uuid.UUID) -> list[VllmInstall]:
        rows = await self.session.scalars(
            select(VllmInstall)
            .where(VllmInstall.machine_id == machine_id)
            .order_by(VllmInstall.created_at.desc())
        )
        return list(rows)

    async def get(self, install_id: uuid.UUID) -> VllmInstall:
        inst = await self.session.get(VllmInstall, install_id)
        if inst is None:
            raise NotFoundError("install not found")
        return inst

    async def create(self, machine_id: uuid.UUID, method: str, version: str) -> VllmInstall:
        m = await self.machine(machine_id)
        if m.status in (MachineStatus.UNREACHABLE, MachineStatus.UNUSABLE):
            raise InvalidStateError(f"the machine is {m.status.value}: fix that and check it again first")
        accel = self._accelerator(m)
        support = {x["id"]: x for x in method_support(self.cfg, m, accel)}
        if method not in support:
            raise ValidationError(f"unknown install method {method!r}")
        if not support[method]["available"]:
            raise ValidationError(
                f"{support[method]['label']} isn't available: {', '.join(support[method]['missing'])}"
            )
        version = version.strip()
        if not _TAG.match(version):
            raise ValidationError("a version or tag uses letters, digits, '.', '_' and '-' only")
        if method == "docker":
            target, shown = f"{accel.install.docker_image}:{version}", display_version(accel, version)
        else:
            target, shown = env_path(m.workspace, version), version
        busy = await self.session.scalar(
            select(VllmInstall.id).where(
                VllmInstall.machine_id == m.id, VllmInstall.target == target, VllmInstall.status.in_(ACTIVE)
            )
        )
        if busy:
            raise ConflictError("this version is already being installed")
        inst = VllmInstall(machine_id=m.id, method=method, accelerator=accel.id, version=shown, target=target)
        self.session.add(inst)
        await self.session.commit()
        await get_queue(Queue.GPU).publish({"type": "install_vllm", "install_id": str(inst.id)})
        return inst

    async def cancel(self, install_id: uuid.UUID) -> VllmInstall:
        inst = await self.get(install_id)
        if inst.status == InstallStatus.QUEUED:
            inst.status, inst.finished_at = InstallStatus.CANCELLED, utcnow()
        elif inst.status == InstallStatus.RUNNING:
            inst.status = InstallStatus.CANCELLING
        else:
            raise InvalidStateError(f"the install is {inst.status.value}")
        await self.session.commit()
        return inst

    async def remove(self, install_id: uuid.UUID) -> VllmInstall:
        inst = await self.get(install_id)
        if inst.status not in (InstallStatus.COMPLETED, InstallStatus.FAILED, InstallStatus.CANCELLED):
            raise InvalidStateError(f"the install is {inst.status.value}")
        m = await self.machine(inst.machine_id)
        accel = self.cfg.accelerator(inst.accelerator) or self._accelerator(m)
        commands = self.cfg.install.docker if inst.method == "docker" else self.cfg.install.python
        command = ssh.job_command(render(self.cfg, commands.remove, m, inst, accel))
        async with ssh.connect(await _target(m), self.cfg.ssh) as conn:
            out = await ssh.run(conn, command, self.cfg.ssh.command_timeout_seconds * 10)
        missing = "No such image" in out.stdout or "No such image" in out.stderr
        if not out.ok and not missing:
            raise ValidationError(f"couldn't remove it: {out.reason()}")
        inst.status = InstallStatus.REMOVED
        await self.session.commit()
        from frontierlm.modules.gpu.service import GpuService

        await GpuService(self.session).recheck(m.id)
        return inst


async def run_install(install_id: uuid.UUID) -> None:
    cfg = load_config()
    async with session_scope() as session:
        inst = await session.get(VllmInstall, install_id)
        if inst is None:
            return
        if (
            inst.status == InstallStatus.RUNNING
            and inst.heartbeat_at
            and utcnow() - inst.heartbeat_at > STALE_AFTER
        ):
            inst.status, inst.error, inst.finished_at = (
                InstallStatus.FAILED,
                "the worker stopped during the install",
                utcnow(),
            )
            return
        if inst.status != InstallStatus.QUEUED:
            return  # finished, cancelled, or redelivered while still running
        m = await session.get(GpuMachine, inst.machine_id)
        accel = cfg.accelerator(inst.accelerator)
        if m is None or accel is None:
            inst.status, inst.error = InstallStatus.FAILED, "machine or accelerator no longer configured"
            return
        inst.status, inst.started_at, inst.heartbeat_at, inst.log = (
            InstallStatus.RUNNING,
            utcnow(),
            utcnow(),
            "",
        )
        session.expunge(m)
        commands = cfg.install.docker if inst.method == "docker" else cfg.install.python
        script, verify = (
            render(cfg, commands.command, m, inst, accel),
            render(cfg, commands.verify, m, inst, accel),
        )

    buffer: list[str] = []
    state: dict[str, Any] = {"log": "", "pgid": None, "flushed": time.monotonic(), "cancel": False}

    async def flush(force: bool = False) -> None:
        if not force and time.monotonic() - state["flushed"] < FLUSH_SECONDS:
            return
        state["flushed"] = time.monotonic()
        if buffer:
            text = "".join(buffer)
            buffer.clear()
            if state["pgid"] is None and ssh.PGID_MARKER in text:
                line = next(ln for ln in text.splitlines() if ln.startswith(ssh.PGID_MARKER))
                state["pgid"] = int(line[len(ssh.PGID_MARKER) :].strip() or 0) or None
                text = text.replace(line + "\n", "", 1)
            state["log"] = trim(state["log"] + text, cfg.install.log_max_bytes)
        async with session_scope() as session:
            row = await session.get(VllmInstall, install_id)
            if row is None:
                return
            row.log, row.pgid, row.heartbeat_at = state["log"], state["pgid"], utcnow()
            state["cancel"] = row.status == InstallStatus.CANCELLING

    error, status, exit_code = None, InstallStatus.FAILED, None
    try:
        async with ssh.connect(await _target(m), cfg.ssh) as conn:

            async def on_output(chunk: str) -> None:
                buffer.append(chunk)

            async def watch() -> None:
                killed = False
                while True:
                    await asyncio.sleep(FLUSH_SECONDS)
                    await flush(force=True)
                    if state["cancel"] and state["pgid"] and not killed:
                        killed = True
                        await ssh.run(conn, ssh.kill_command(state["pgid"]), cfg.ssh.command_timeout_seconds)

            watcher = asyncio.create_task(watch())
            try:
                exit_code = await ssh.stream(
                    conn, ssh.job_command(script), on_output, cfg.install.timeout_seconds
                )
            finally:
                watcher.cancel()
            await flush(force=True)
            async with session_scope() as session:
                row = await session.get(VllmInstall, install_id)
                cancelled = row is not None and row.status == InstallStatus.CANCELLING
            if cancelled:
                status = InstallStatus.CANCELLED
            elif exit_code == 0:
                check = await ssh.run(conn, ssh.job_command(verify), cfg.ssh.command_timeout_seconds)
                if check.ok:
                    status = InstallStatus.COMPLETED
                    lines = check.stdout.strip().splitlines()
                    buffer.append(f"\n✓ verified: {lines[-1] if lines else 'ok'}\n")
                else:
                    error = f"installed, but the check afterwards failed: {check.reason()}"
            else:
                error = f"the install exited with status {exit_code}"
    except TimeoutError:
        error = f"timed out after {cfg.install.timeout_seconds:.0f}s"
    except ValidationError as exc:
        error = exc.message
    except Exception as exc:
        log.exception("gpu.install_failed", install_id=str(install_id))
        error = f"install failed: {exc.__class__.__name__}"

    await flush(force=True)
    async with session_scope() as session:
        row = await session.get(VllmInstall, install_id)
        if row is None:
            return
        row.status, row.error, row.finished_at = status, error, utcnow()
        if status == InstallStatus.COMPLETED:
            from frontierlm.modules.gpu.service import GpuService

            await GpuService(session).recheck(row.machine_id)
    log.info("gpu.install_finished", install_id=str(install_id), status=status.value, exit_code=exit_code)
