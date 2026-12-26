"""Runs the machine check over any command runner (SSH in production, a fake in tests)."""

from __future__ import annotations

import re
import shlex
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from frontierlm.core.errors import ValidationError
from frontierlm.modules.gpu import parsers
from frontierlm.modules.gpu.config import Accelerator, CheckSpec, MachinesConfig
from frontierlm.modules.gpu.parsers import Outcome, Output

Runner = Callable[[str], Awaitable[Output]]

_WORKSPACE = re.compile(r"^(~|~/[A-Za-z0-9_./-]*|/[A-Za-z0-9_./-]*)$")
_GLOB = re.compile(r"^[A-Za-z0-9_./*$-]+$")


def validate_workspace(path: str) -> str:
    path = path.strip().rstrip("/") or "/"
    if not _WORKSPACE.match(path) or ".." in path.split("/"):
        raise ValidationError(
            "workspace must be an absolute path or start with ~/ (letters, digits, _ . / - only)"
        )
    return path


def shell_path(path: str) -> str:
    """Quotes a path for sh while keeping ~ as the login user's home."""
    if path == "~":
        return '"$HOME"'
    if path.startswith("~/"):
        return '"$HOME"/' + shlex.quote(path[2:])
    return shlex.quote(path)


def glob_path(pattern: str, workspace: str) -> str:
    """An unquoted glob, so it expands on the machine: only a safe character set is allowed."""
    expanded = pattern.replace("{workspace}", workspace)
    if expanded.startswith("~"):
        expanded = "$HOME" + expanded[1:]
    if not _GLOB.match(expanded):
        raise ValidationError(f"unsafe path pattern in config: {pattern!r}")
    return expanded


def render(command: str, cfg: MachinesConfig, workspace: str, images: list[str] | None = None) -> str:
    return command.format(
        workspace=shell_path(workspace),
        pythons=" ".join(glob_path(p, workspace) for p in cfg.vllm.python_candidates),
        patterns=shlex.quote("|".join(re.escape(p) for p in cfg.vllm.process_patterns) or "^$"),
        images=" ".join(shlex.quote(i) for i in images or []),
    )


def wrap(command: str) -> str:
    """Runs under a POSIX login shell whatever the user's shell is, with C-locale output."""
    return "LC_ALL=C sh -lc " + shlex.quote(command)


@dataclass
class StepResult:
    id: str
    label: str
    severity: str
    status: parsers.Status
    summary: str
    fix: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Report:
    status: str  # ready | warning | unusable
    steps: list[StepResult]
    facts: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "steps": [asdict(s) for s in self.steps], "facts": self.facts}


@dataclass
class Detected:
    accelerator: Accelerator
    devices: list[dict[str, Any]]


class MachineCheck:
    def __init__(self, run: Runner, cfg: MachinesConfig, workspace: str) -> None:
        self.run = run
        self.cfg = cfg
        self.workspace = validate_workspace(workspace)
        self.detected: list[Detected] = []
        self.results: dict[str, StepResult] = {}

    async def _exec(self, command: str, images: list[str] | None = None) -> Output:
        return await self.run(wrap(render(command, self.cfg, self.workspace, images)))

    # ---- built-in steps -----------------------------------------------------------------
    async def _accelerators(self) -> Outcome:
        found: list[Detected] = []
        failures: dict[str, str] = {}
        for fallback in (False, True):
            for accel in (a for a in self.cfg.accelerators if a.fallback == fallback):
                out = await self._exec(accel.detect)
                try:
                    devices = (
                        parsers.DEVICE_PARSERS[accel.parser](out, **_parser_args(accel)) if out.ok else []
                    )
                except (ValueError, KeyError) as exc:
                    devices, failures[accel.id] = [], f"unreadable output ({exc.__class__.__name__})"
                if not devices:
                    failures.setdefault(accel.id, out.reason() if not out.ok else "no devices")
                    continue
                arch = None
                if accel.arch_command:
                    arch_out = await self._exec(accel.arch_command)
                    arch = (
                        arch_out.stdout.strip().splitlines()[0]
                        if arch_out.ok and arch_out.stdout.strip()
                        else None
                    )
                for d in devices:
                    d.setdefault("arch", arch)
                    d["features"] = [f.feature for f in accel.features if f.applies(d)]
                found.append(Detected(accel, devices))
            if found:
                break
        self.detected = found
        data = {"accelerators": [_family(d) for d in found], "not_found": failures}
        if not found:
            return Outcome("fail", "no supported accelerator found", data)
        summary = "; ".join(_family_summary(d) for d in found)
        if all(d.accelerator.fallback for d in found):
            return Outcome("warn", f"{summary}: no GPU found, only small models will run", data)
        return Outcome("pass", summary, data)

    async def _runtime(self) -> Outcome:
        probes = [(d.accelerator, d.accelerator.runtime) for d in self.detected if d.accelerator.runtime]
        if not probes:
            return Outcome("skip", "not applicable")
        found: list[dict[str, Any]] = []
        status: parsers.Status = "pass"
        for accel, probe in probes:
            assert probe is not None
            out = await self._exec(probe.command)
            m = re.search(probe.pattern, out.stdout) if out.ok else None
            version = m.group(1) if m else None
            ok = version is not None and parsers.at_least(version, probe.min_version)
            if not ok:
                status = "fail"
            text = (
                f"{probe.label} {version}"
                if version
                else f"{probe.label}: {out.reason() if not out.ok else 'unknown'}"
            )
            if version and not ok:
                text += f" (needs {probe.min_version}+)"
            found.append(
                {"accelerator": accel.id, "label": probe.label, "version": version, "ok": ok, "text": text}
            )
        return Outcome(status, " · ".join(str(f["text"]) for f in found), {"runtimes": found})

    async def _docker_accelerator(self) -> Outcome:
        probes = [d.accelerator for d in self.detected if d.accelerator.docker]
        if not probes:
            return Outcome("skip", "not applicable")
        results = []
        for accel in probes:
            probe = accel.docker
            assert probe is not None
            out = await self._exec(probe.command)
            ok = any(m.lower() in out.stdout.lower() for m in probe.match)
            results.append({"accelerator": accel.id, "label": probe.label, "ok": ok})
        status: parsers.Status = "pass" if all(r["ok"] for r in results) else "fail"
        summary = " · ".join(f"{r['label']}: {'ready' if r['ok'] else 'not set up'}" for r in results)
        return Outcome(status, summary, {"docker_accelerators": results})

    async def _vllm_docker(self) -> Outcome:
        images = [i for d in self.detected for i in d.accelerator.docker_images]
        if not images:
            return Outcome("skip", "no images for these accelerators")
        script = (
            "for i in {images}; do docker images --format "
            "'{{{{.Repository}}}}:{{{{.Tag}}}}\t{{{{.ID}}}}\t{{{{.Size}}}}' \"$i\" 2>/dev/null; done; true"
        )
        outcome = parsers.docker_images(await self._exec(script, images))
        patterns = {
            d.accelerator.install.docker_image: d.accelerator.install.tag_pattern
            for d in self.detected
            if d.accelerator.install.docker_image and d.accelerator.install.tag_pattern
        }
        for inst in outcome.data["installs"]:
            inst["tag"] = inst["version"]
            m = re.match(patterns.get(inst["image"]) or r"^v?(?P<version>\d+(\.\d+)+)$", inst["tag"])
            if m:
                inst["version"] = m.group("version")
        return outcome

    # ---- run --------------------------------------------------------------------------
    async def _step(self, spec: CheckSpec) -> Outcome:
        if spec.builtin:
            builtin = {
                "accelerators": self._accelerators,
                "runtime": self._runtime,
                "docker_accelerator": self._docker_accelerator,
                "vllm_docker": self._vllm_docker,
            }.get(spec.id)
            if builtin is None:
                raise ValidationError(f"unknown built-in check {spec.id!r}")
            return await builtin()
        assert spec.command and spec.parser
        parser = parsers.STEP_PARSERS.get(spec.parser)
        if parser is None:
            raise ValidationError(f"unknown parser {spec.parser!r} in check {spec.id!r}")
        out = await self._exec(spec.command)
        return parser(out, min_version=spec.min_version, min_free_gb=spec.min_free_gb)

    async def run_all(self, on_step: Callable[[StepResult], Awaitable[None]] | None = None) -> Report:
        steps = []
        for spec in self.cfg.checks:
            try:
                outcome = await self._step(spec)
            except ValidationError:
                raise
            except Exception as exc:  # one broken step must not hide the others
                outcome = Outcome("fail", f"check failed: {exc.__class__.__name__}")
            result = StepResult(
                spec.id,
                spec.label,
                spec.severity,
                outcome.status,
                outcome.summary,
                spec.fix if outcome.status in ("fail", "warn") else "",
                outcome.data,
            )
            self.results[spec.id] = result
            steps.append(result)
            if on_step:
                await on_step(result)
        return Report(self._status(steps), steps, self._facts(steps))

    @staticmethod
    def _status(steps: list[StepResult]) -> str:
        if any(s.status == "fail" and s.severity == "required" for s in steps):
            return "unusable"
        if any(s.status == "warn" or (s.status == "fail" and s.severity == "warning") for s in steps):
            return "warning"
        return "ready"

    def _facts(self, steps: list[StepResult]) -> dict[str, Any]:
        facts: dict[str, Any] = {}
        for s in steps:
            facts.update({k: v for k, v in s.data.items() if k not in ("installs", "not_found")})
        facts["vllm_installs"] = [i for s in steps for i in s.data.get("installs", [])]
        devices = [dev for d in self.detected for dev in d.devices]
        facts["device_count"] = len(devices)
        facts["memory_per_device"] = devices[0].get("memory_total") if devices else None
        facts["accelerator_memory_total"] = sum(dev.get("memory_total") or 0 for dev in devices) or None
        facts["accelerator_memory_free"] = sum(dev.get("memory_free") or 0 for dev in devices) or None
        passed = {s.id for s in steps if s.status == "pass"}
        methods = [
            {
                "id": m.id,
                "label": m.label,
                "available": set(m.requires) <= passed,
                "missing": sorted(set(m.requires) - passed),
            }
            for m in self.cfg.install_methods
        ]
        facts["install_methods"] = methods
        facts["recommended_install"] = next((m["id"] for m in methods if m["available"]), None)
        return facts


def _parser_args(accel: Accelerator) -> dict[str, Any]:
    return {"columns": accel.columns, "memory_unit": accel.memory_unit} if accel.parser == "smi_csv" else {}


def _family(d: Detected) -> dict[str, Any]:
    return {
        "id": d.accelerator.id,
        "label": d.accelerator.label,
        "fallback": d.accelerator.fallback,
        "devices": d.devices,
    }


def _family_summary(d: Detected) -> str:
    names: dict[str, int] = {}
    for dev in d.devices:
        names[str(dev.get("name"))] = names.get(str(dev.get("name")), 0) + 1
    mem = d.devices[0].get("memory_total")
    parts = [f"{n} × {name}" if n > 1 else name for name, n in names.items()]
    return ", ".join(parts) + (
        f" · {parsers.gb(mem)} each" if mem and len(d.devices) > 1 else f" · {parsers.gb(mem)}" if mem else ""
    )
