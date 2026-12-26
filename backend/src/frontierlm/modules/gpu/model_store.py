"""Models on a machine: Hugging Face downloads (pinned, resumable, checksummed) and existing folders."""

from __future__ import annotations

import json
import re
import shlex
import uuid
from datetime import timedelta
from fnmatch import fnmatch
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ConflictError, InvalidStateError, NotFoundError, ValidationError
from frontierlm.core.logging import get_logger
from frontierlm.core.time import utcnow
from frontierlm.db.session import session_scope
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.modules.gpu import hub, ssh
from frontierlm.modules.gpu.checks import glob_path, shell_path, validate_workspace
from frontierlm.modules.gpu.config import MachinesConfig, ModelsSettings, load_config
from frontierlm.modules.gpu.installs import _target
from frontierlm.modules.gpu.jobs import RemoteJob
from frontierlm.modules.gpu.models import GpuMachine, MachineModel, MachineStatus, ModelFileStatus
from frontierlm.modules.registry import credentials
from frontierlm.modules.registry.models import AppSetting, Credential

log = get_logger(__name__)
HF_TOKEN_SETTING = "gpu.huggingface_credential"
ACTIVE = (
    ModelFileStatus.QUEUED,
    ModelFileStatus.DOWNLOADING,
    ModelFileStatus.VERIFYING,
    ModelFileStatus.CANCELLING,
)
KEPT = (*ACTIVE, ModelFileStatus.READY)
STALE_AFTER = timedelta(minutes=3)
_HF_CACHE = re.compile(r"/models--(?P<org>[^/]+?)--(?P<name>[^/]+)/snapshots/(?P<sha>[0-9a-f]{7,64})/?$")


# ---- paths and scripts ----------------------------------------------------------------------


def models_folder(ms: ModelsSettings, workspace: str) -> str:
    return validate_workspace(ms.folder.replace("{workspace}", workspace))


def download_dir(ms: ModelsSettings, workspace: str, repo_id: str, sha: str) -> str:
    return validate_workspace(f"{models_folder(ms, workspace)}/{repo_id}/{sha}")


def download_script(
    ms: ModelsSettings, path: str, repo_id: str, sha: str, files: list[dict[str, Any]]
) -> str:
    q = shlex.quote
    total = sum(int(f["size"]) for f in files)
    headroom = int(ms.disk_headroom_gb * 1024**3)
    lines = [
        "set -e",
        f"d={shell_path(path)}",
        'mkdir -p "$d"',
        'hdr=$(mktemp); chmod 600 "$hdr"; trap \'rm -f "$hdr"\' EXIT',
        "IFS= read -r tok || true",
        'if [ -n "$tok" ]; then printf \'Authorization: Bearer %s\\n\' "$tok" > "$hdr"; fi',
        'have=$(du -sb "$d" | cut -f1)',
        "avail=$(df -PB1 \"$d\" | awk 'NR==2{print $4}')",
        f"need=$(( {total} - have + {headroom} ))",
        'if [ "$avail" -lt "$need" ]; then',
        '  echo "Not enough disk: $avail bytes free, $need needed" >&2; exit 28',
        "fi",
    ]
    hub_url = ms.huggingface_endpoint.rstrip("/")
    for i, f in enumerate(files, 1):
        name, size = f["name"], int(f["size"])
        url = f"{hub_url}/{repo_id}/resolve/{sha}/{quote(name)}"
        download = ms.download_file.format(dest='"$f"', url=q(url))
        lines += [
            f"echo {q(f'[{i}/{len(files)}] {name} ({size} bytes)')}",
            f'f="$d"/{q(name)}; mkdir -p "$(dirname "$f")"',
            f'if [ "$(stat -c %s "$f" 2>/dev/null || echo -1)" = {size} ]; then echo "  already downloaded"; '
            f"else {download}; fi",
            f'[ "$(stat -c %s "$f")" = {size} ] || {{ echo {q(f"Size mismatch: {name}")} >&2; exit 1; }}',
        ]
    sums = [f"{f['sha256']}  {f['name']}" for f in files if f.get("sha256")]
    if ms.verify_checksums and sums:
        lines += ['echo "@@verifying"', 'echo "Checking checksums…"', 'cd "$d"']
        lines += [f"printf '%s\\n' {' '.join(q(s) for s in sums)} | sha256sum -c --quiet -"]
        lines += ['echo "Checksums match."']
    marker = json.dumps({"repo_id": repo_id, "commit": sha, "files": len(files), "by": "frontierlm"})
    lines += [f"printf '%s\\n' {q(marker)} > \"$d\"/.frontierlm.json", 'echo "Done."']
    return "\n".join(lines)


def scan_script(cfg: MachinesConfig, workspace: str) -> str:
    ms = cfg.models
    roots = " ".join(glob_path(p, workspace) for p in ms.search_paths)
    exts = "|".join(re.escape(p[2:]) for p in ms.weight_patterns if p.startswith("*."))
    return (
        f'for root in {roots}; do [ -d "$root" ] || continue; '
        f"find -L \"$root\" -maxdepth {int(ms.search_depth)} -name config.json -printf '%h\\n' 2>/dev/null; "
        "done | sort -u | head -500 | while IFS= read -r d; do "
        f'n=$(ls "$d" 2>/dev/null | grep -c -E {shlex.quote(rf"\.({exts})$")} || true); '
        '[ "$n" -gt 0 ] || continue; '
        's=$(du -sbL "$d" 2>/dev/null | cut -f1); '
        'a=$(tr -d \' \\n\\t\' < "$d/config.json" | grep -o \'"architectures":\\["[^"]*\' '
        "| head -1 | sed 's/.*\\[\"//'); "
        "m=$(cat \"$d/.frontierlm.json\" 2>/dev/null | head -c 2000 | tr -d '\\n'); "
        'printf \'%s\\t%s\\t%s\\t%s\\t%s\\n\' "$d" "$s" "$n" "$a" "$m"; done'
    )


def inspect_script(path: str) -> str:
    return (
        f"p={shell_path(path)}; "
        '[ -d "$p" ] || { echo "That folder doesn\'t exist on the machine." >&2; exit 2; }; '
        '[ -f "$p/config.json" ] || { echo "No config.json in that folder: vLLM needs it." >&2; exit 3; }; '
        'echo @@config; head -c 500000 "$p/config.json"; echo; '
        "echo @@files; cd \"$p\" && find -L . -maxdepth 3 -type f -printf '%s\\t%P\\n' | head -2000; "
        'echo @@marker; cat "$p/.frontierlm.json" 2>/dev/null || true'
    )


def parse_scan(stdout: str) -> list[dict[str, Any]]:
    found = []
    for line in stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or not parts[0].startswith("/"):
            continue
        path, size, weights, arch = parts[:4]
        marker: dict[str, Any] = {}
        if len(parts) > 4 and parts[4].strip():
            try:
                marker = json.loads(parts[4])
            except ValueError:
                marker = {}
        cache = _HF_CACHE.search(path)
        repo = marker.get("repo_id") or (f"{cache['org']}/{cache['name']}" if cache else None)
        found.append(
            {
                "path": path,
                "size": int(size) if size.isdigit() else None,
                "weight_files": int(weights) if weights.isdigit() else 0,
                "architecture": arch or None,
                "repo_id": repo,
                "commit": marker.get("commit") or (cache["sha"] if cache else None),
                "by_frontierlm": marker.get("by") == "frontierlm",
            }
        )
    return found


def parse_inspect(stdout: str, ms: ModelsSettings) -> dict[str, Any]:
    sections: dict[str, list[str]] = {"config": [], "files": [], "marker": []}
    current = None
    for line in stdout.splitlines():
        if line in ("@@config", "@@files", "@@marker"):
            current = line[2:]
            continue
        if current:
            sections[current].append(line)
    try:
        config = json.loads("\n".join(sections["config"]))
    except ValueError as exc:
        raise ValidationError("config.json in that folder isn't valid JSON") from exc
    files = []
    for line in sections["files"]:
        size, _, name = line.partition("\t")
        if size.isdigit() and name and name != ".frontierlm.json":
            files.append({"name": name, "size": int(size)})
    weights = [f for f in files if any(fnmatch(str(f["name"]), p) for p in ms.weight_patterns)]
    if not weights:
        raise ValidationError("No weight files in that folder (safetensors, bin, pt or gguf).")
    try:
        marker = json.loads("\n".join(sections["marker"]).strip() or "{}")
    except ValueError:
        marker = {}
    return {"config": config, "files": files, "marker": marker}


# ---- Hugging Face token ---------------------------------------------------------------------


async def hf_token(session: AsyncSession) -> tuple[str | None, str | None]:
    """The token to use and where it came from: saved in the UI, or HF_TOKEN in the environment."""
    row = await session.get(AppSetting, HF_TOKEN_SETTING)
    if row:
        cred = await session.get(Credential, uuid.UUID(row.value))
        if cred:
            return await credentials.decrypt(cred.ciphertext), "saved"
    env = get_settings().huggingface_token
    return (env.get_secret_value(), "environment") if env else (None, None)


async def token_status(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(AppSetting, HF_TOKEN_SETTING)
    cred = await session.get(Credential, uuid.UUID(row.value)) if row else None
    if cred:
        return {"source": "saved", "hint": cred.hint}
    return {"source": "environment" if get_settings().huggingface_token else None, "hint": None}


async def save_token(session: AsyncSession, token: str) -> dict[str, Any]:
    token = token.strip()
    async with httpx.AsyncClient(timeout=20) as client:
        user = await hub.whoami(client, load_config().models, token)
    await delete_token(session, commit=False)
    cred = await credentials.store(session, "huggingface", token)
    await session.execute(
        insert(AppSetting)
        .values(key=HF_TOKEN_SETTING, value=str(cred.id))
        .on_conflict_do_update(index_elements=["key"], set_={"value": str(cred.id)})
    )
    await session.commit()
    return {"source": "saved", "hint": cred.hint, "user": user}


async def delete_token(session: AsyncSession, commit: bool = True) -> None:
    row = await session.get(AppSetting, HF_TOKEN_SETTING)
    if row:
        cred = await session.get(Credential, uuid.UUID(row.value))
        if cred:
            await session.delete(cred)
        await session.delete(row)
    if commit:
        await session.commit()


# ---- service --------------------------------------------------------------------------------


class ModelStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.cfg = load_config()

    async def machine(self, machine_id: uuid.UUID) -> GpuMachine:
        m = await self.session.get(GpuMachine, machine_id)
        if m is None:
            raise NotFoundError("machine not found")
        return m

    async def get(self, model_id: uuid.UUID) -> MachineModel:
        row = await self.session.get(MachineModel, model_id)
        if row is None:
            raise NotFoundError("model not found")
        return row

    async def list_for(self, machine_id: uuid.UUID) -> list[MachineModel]:
        rows = await self.session.scalars(
            select(MachineModel)
            .where(MachineModel.machine_id == machine_id, MachineModel.status != ModelFileStatus.REMOVED)
            .order_by(MachineModel.created_at.desc())
        )
        return list(rows)

    async def search(self, query: str) -> list[dict[str, Any]]:
        token, _ = await hf_token(self.session)
        async with httpx.AsyncClient(timeout=20) as client:
            return await hub.search(client, self.cfg.models, query, token)

    async def lookup(self, machine_id: uuid.UUID, repo_id: str, revision: str) -> dict[str, Any]:
        m = await self.machine(machine_id)
        token, _ = await hf_token(self.session)
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
                info = await hub.lookup(client, self.cfg.models, repo_id, revision, token)
        except httpx.HTTPError as exc:
            raise ValidationError(f"couldn't reach Hugging Face ({exc.__class__.__name__})") from exc
        free = m.facts.get("disk_free")
        need = info["total_bytes"] + int(self.cfg.models.disk_headroom_gb * 1024**3)
        info["path"] = download_dir(self.cfg.models, m.workspace, info["repo_id"], info["sha"])
        info["disk_free"] = free
        info["fits_disk"] = free is None or free >= need
        if free is not None and free < need:
            info["warnings"].append(
                f"Not enough disk: {free / 1024**3:.0f} GB free, about {need / 1024**3:.0f} GB needed."
            )
        info["already"] = await self._existing(m.id, info["path"])
        return info

    async def _existing(self, machine_id: uuid.UUID, path: str) -> str | None:
        row = await self.session.scalar(
            select(MachineModel).where(
                MachineModel.machine_id == machine_id,
                MachineModel.path == path,
                MachineModel.status.in_(KEPT),
            )
        )
        return str(row.id) if row else None

    async def download(self, machine_id: uuid.UUID, repo_id: str, revision: str) -> MachineModel:
        m = await self.machine(machine_id)
        if m.status in (MachineStatus.UNREACHABLE, MachineStatus.UNUSABLE):
            raise InvalidStateError(f"the machine is {m.status.value}: fix that and check it again first")
        info = await self.lookup(machine_id, repo_id, revision)
        if info["already"]:
            raise ConflictError("this model at this commit is already on the machine or downloading")
        if not info["access"]:
            raise ValidationError(info["warnings"][0])
        if not info["files"] or info["weight_format"] == "none":
            raise ValidationError(info["warnings"][0] if info["warnings"] else "nothing to download")
        if not info["fits_disk"]:
            raise ValidationError(info["warnings"][-1])
        row = MachineModel(
            machine_id=m.id,
            source="huggingface",
            repo_id=info["repo_id"],
            revision=info["revision"],
            commit_sha=info["sha"],
            path=info["path"],
            total_bytes=info["total_bytes"],
            done_bytes=0,
            files=info["files"],
            config=info["config"],
            info={
                k: info[k]
                for k in ("license", "gated", "architectures", "parameters", "weight_format", "pipeline_tag")
            },
        )
        self.session.add(row)
        await self.session.commit()
        await get_queue(Queue.GPU).publish({"type": "download_model", "model_id": str(row.id)})
        return row

    async def scan(self, machine_id: uuid.UUID) -> list[dict[str, Any]]:
        m = await self.machine(machine_id)
        async with ssh.connect(await _target(m), self.cfg.ssh) as conn:
            out = await ssh.run(
                conn,
                ssh.job_command(scan_script(self.cfg, m.workspace)),
                self.cfg.ssh.command_timeout_seconds * 2,
            )
        if not out.ok:
            raise ValidationError(f"couldn't scan the machine: {out.reason()}")
        found = parse_scan(out.stdout)
        known = {
            r.path: str(r.id)
            for r in await self.session.scalars(
                select(MachineModel).where(MachineModel.machine_id == m.id, MachineModel.status.in_(KEPT))
            )
        }
        for f in found:
            f["added"] = known.get(f["path"])
        return found

    async def register(self, machine_id: uuid.UUID, path: str) -> MachineModel:
        m = await self.machine(machine_id)
        path = validate_workspace(path)
        if await self._existing(m.id, path):
            raise ConflictError("this folder is already added")
        async with ssh.connect(await _target(m), self.cfg.ssh) as conn:
            out = await ssh.run(
                conn, ssh.job_command(inspect_script(path)), self.cfg.ssh.command_timeout_seconds
            )
        if not out.ok:
            raise ValidationError(out.reason())
        found = parse_inspect(out.stdout, self.cfg.models)
        config, files, marker = found["config"], found["files"], found["marker"]
        cache = _HF_CACHE.search(path)
        weights = [f for f in files if any(fnmatch(f["name"], p) for p in self.cfg.models.weight_patterns)]
        fmt = (
            "safetensors"
            if any(f["name"].endswith(".safetensors") for f in weights)
            else weights[0]["name"].rsplit(".", 1)[-1]
        )
        row = MachineModel(
            machine_id=m.id,
            source="path",
            repo_id=marker.get("repo_id") or (f"{cache['org']}/{cache['name']}" if cache else None),
            commit_sha=marker.get("commit") or (cache["sha"] if cache else None),
            path=path,
            status=ModelFileStatus.READY,
            total_bytes=sum(f["size"] for f in files),
            done_bytes=sum(f["size"] for f in files),
            files=files,
            config=config,
            info={"architectures": config.get("architectures") or [], "weight_format": fmt},
            finished_at=utcnow(),
        )
        self.session.add(row)
        await self.session.commit()
        return row

    async def cancel(self, model_id: uuid.UUID) -> MachineModel:
        row = await self.get(model_id)
        if row.status == ModelFileStatus.QUEUED:
            row.status, row.finished_at = ModelFileStatus.CANCELLED, utcnow()
        elif row.status in (ModelFileStatus.DOWNLOADING, ModelFileStatus.VERIFYING):
            row.status = ModelFileStatus.CANCELLING
        else:
            raise InvalidStateError(f"the model is {row.status.value}")
        await self.session.commit()
        return row

    async def remove(self, model_id: uuid.UUID, delete_files: bool) -> MachineModel:
        """Forgets a model; deletes files only for FrontierLM's own downloads, inside the models folder."""
        row = await self.get(model_id)
        if row.status in ACTIVE:
            raise InvalidStateError("cancel the download first")
        if delete_files:
            m = await self.machine(row.machine_id)
            folder = models_folder(self.cfg.models, m.workspace)
            if row.source != "huggingface" or not row.path.startswith(folder + "/"):
                raise ValidationError(
                    "FrontierLM only deletes models it downloaded; this folder stays on the machine"
                )
            async with ssh.connect(await _target(m), self.cfg.ssh) as conn:
                out = await ssh.run(
                    conn, f"rm -rf {shell_path(row.path)}", self.cfg.ssh.command_timeout_seconds * 5
                )
            if not out.ok:
                raise ValidationError(f"couldn't delete the files: {out.reason()}")
        row.status = ModelFileStatus.REMOVED
        await self.session.commit()
        return row


# ---- worker ---------------------------------------------------------------------------------


async def run_download(model_id: uuid.UUID) -> None:
    cfg = load_config()
    ms = cfg.models
    async with session_scope() as session:
        row = await session.get(MachineModel, model_id)
        if row is None:
            return
        busy = (ModelFileStatus.DOWNLOADING, ModelFileStatus.VERIFYING)
        if row.status in busy and row.heartbeat_at and utcnow() - row.heartbeat_at > STALE_AFTER:
            row.status, row.error, row.finished_at = (
                ModelFileStatus.FAILED,
                "the worker stopped during the download: download it again to resume",
                utcnow(),
            )
            return
        if row.status != ModelFileStatus.QUEUED:
            return
        m = await session.get(GpuMachine, row.machine_id)
        if m is None:
            return
        row.status, row.started_at, row.heartbeat_at, row.log = (
            ModelFileStatus.DOWNLOADING,
            utcnow(),
            utcnow(),
            "",
        )
        session.expunge(m)
        assert row.repo_id and row.commit_sha
        script = download_script(ms, row.path, row.repo_id, row.commit_sha, row.files)
        path = row.path
        token, _ = await hf_token(session)

    state: dict[str, Any] = {"done": 0, "verifying": False}

    async def save(job: RemoteJob) -> bool:
        if "@@verifying" in job.log:
            state["verifying"] = True
            job.log = job.log.replace("@@verifying\n", "")
        async with session_scope() as session:
            r = await session.get(MachineModel, model_id)
            if r is None:
                return False
            r.log, r.pgid, r.heartbeat_at, r.done_bytes = job.log, job.pgid, utcnow(), state["done"]
            if state["verifying"] and r.status == ModelFileStatus.DOWNLOADING:
                r.status = ModelFileStatus.VERIFYING
            return r.status == ModelFileStatus.CANCELLING

    error, status = None, ModelFileStatus.FAILED
    try:
        async with ssh.connect(await _target(m), cfg.ssh) as conn:
            job = RemoteJob(conn, cfg.install.log_max_bytes, cfg.ssh.command_timeout_seconds)

            async def tick(j: RemoteJob) -> bool:
                du = await ssh.run(
                    conn, f"du -sb {shell_path(path)} 2>/dev/null | cut -f1", cfg.ssh.command_timeout_seconds
                )
                if du.ok and du.stdout.strip().isdigit():
                    state["done"] = int(du.stdout.strip())
                return await save(j)

            code = await job.run(
                script, ms.timeout_seconds, tick, ms.progress_seconds, stdin=(token or "") + "\n"
            )
            if await save(job) or job.cancelled:
                status = ModelFileStatus.CANCELLED
                job.note("\nCancelled. Downloading it again resumes where it stopped.\n")
            elif code == 0:
                status = ModelFileStatus.READY
            elif code == 28:
                error = "not enough disk space on the machine"
            else:
                lines = [ln for ln in job.log.strip().splitlines() if ln.strip()]
                error = f"the download stopped (status {code}): {lines[-1][:300] if lines else 'no output'}"
            job.drain()
            await save(job)
    except TimeoutError:
        error = f"timed out after {ms.timeout_seconds:.0f}s"
    except ValidationError as exc:
        error = exc.message
    except Exception as exc:
        log.exception("gpu.download_failed", model_id=str(model_id))
        error = f"download failed: {exc.__class__.__name__}"

    async with session_scope() as session:
        r = await session.get(MachineModel, model_id)
        if r is None:
            return
        r.status, r.error, r.finished_at = status, error, utcnow()
        if status == ModelFileStatus.READY:
            r.done_bytes = r.total_bytes
    log.info("gpu.download_finished", model_id=str(model_id), status=status.value)
