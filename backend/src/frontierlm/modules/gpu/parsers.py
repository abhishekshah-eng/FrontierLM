"""Readers for the machine check's command output."""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

Status = Literal["pass", "warn", "fail", "skip"]
UNITS = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}


@dataclass
class Output:
    stdout: str = ""
    stderr: str = ""
    exit_status: int | None = 0
    error: str | None = None  # couldn't run at all (timeout, channel error)

    @property
    def ok(self) -> bool:
        return self.error is None and self.exit_status == 0

    def reason(self) -> str:
        if self.error:
            return self.error
        if self.exit_status == 127:
            return "command not found"
        line = next((ln for ln in (self.stderr or self.stdout).splitlines() if ln.strip()), "")
        return line.strip()[:300] or f"exited with status {self.exit_status}"


@dataclass
class Outcome:
    status: Status
    summary: str
    data: dict[str, Any] = field(default_factory=dict)


def version_tuple(text: str | None) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text or "")[:3])


def at_least(version: str | None, minimum: str | None) -> bool:
    return not minimum or (bool(version) and version_tuple(version) >= version_tuple(minimum))


def _num(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _lookup(row: dict[str, Any], *needles: str) -> Any:
    """First value whose key contains every needle (case-insensitive): vendor JSON keys vary."""
    for key, value in row.items():
        k = key.lower()
        if all(n in k for n in needles):
            return value
    return None


def gb(n: float | None) -> str:
    return "?" if n is None else f"{n / 1024**3:.0f} GB" if n >= 10 * 1024**3 else f"{n / 1024**3:.1f} GB"


# ---- accelerators: each returns a list of devices -------------------------------------------


def smi_csv(out: Output, columns: list[str], memory_unit: str = "MiB") -> list[dict[str, Any]]:
    unit = UNITS[memory_unit]
    devices = []
    for row in csv.reader(io.StringIO(out.stdout)):
        cells = [c.strip() for c in row]
        if len(cells) < len(columns):
            continue
        d: dict[str, Any] = dict(zip(columns, cells, strict=False))
        for key in ("memory_total", "memory_used", "memory_free"):
            if key in d:
                v = _num(d[key])
                d[key] = int(v * unit) if v is not None else None
        for key in ("index", "utilization"):
            if key in d:
                v = _num(d[key])
                d[key] = int(v) if v is not None else None
        if "compute_capability" in d:
            d["compute_capability"] = _num(d["compute_capability"])
        devices.append(d)
    return devices


def rocm_smi_json(out: Output) -> list[dict[str, Any]]:
    data = json.loads(out.stdout or "{}")
    devices = []
    for i, (card, info) in enumerate(sorted(data.items())):
        if not card.lower().startswith("card") or not isinstance(info, dict):
            continue
        total = _num(_lookup(info, "vram", "total", "memory"))
        used = _num(_lookup(info, "vram", "used"))
        devices.append(
            {
                "index": i,
                "name": _lookup(info, "card", "series") or _lookup(info, "card", "model") or card,
                "uuid": _lookup(info, "unique", "id"),
                "memory_total": int(total) if total else None,
                "memory_used": int(used) if used is not None else None,
                "memory_free": int(total - used) if total and used is not None else None,
            }
        )
    return devices


def xpu_smi_json(out: Output) -> list[dict[str, Any]]:
    data = json.loads(out.stdout or "{}")
    devices: list[dict[str, Any]] = []
    for d in data.get("device_list", []) if isinstance(data, dict) else []:
        total = _num(_lookup(d, "memory", "size"))
        devices.append(
            {
                "index": d.get("device_id", len(devices)),
                "name": d.get("device_name") or "Intel GPU",
                "uuid": d.get("uuid"),
                "memory_total": int(total) if total else None,
            }
        )
    return devices


def neuron_json(out: Output) -> list[dict[str, Any]]:
    data = json.loads(out.stdout or "[]")
    rows = data if isinstance(data, list) else data.get("neuron_devices", [])
    devices: list[dict[str, Any]] = []
    for d in rows:
        if not isinstance(d, dict):
            continue
        total = _num(_lookup(d, "memory", "size"))
        name = _lookup(d, "device", "type") or _lookup(d, "instance", "type") or "Neuron device"
        devices.append(
            {
                "index": d.get("neuron_device", len(devices)),
                "name": str(name),
                "cores": d.get("nc_count"),
                "memory_total": int(total) if total else None,
            }
        )
    return devices


def tpu(out: Output) -> list[dict[str, Any]]:
    lines = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
    kind = next((ln for ln in lines if not ln.startswith("/dev/")), None)
    chips = [ln for ln in lines if ln.startswith("/dev/")]
    if not kind:  # /dev/accel alone may be a laptop NPU
        return []
    name = f"TPU {kind}" if kind else "TPU"
    return [{"index": i, "name": name} for i in range(max(1, len(chips)))]


def cpu_device(out: Output) -> list[dict[str, Any]]:
    lines = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
    if not lines or not lines[0].isdigit():
        return []
    isa = lines[1] if len(lines) > 1 else None
    return [{"index": 0, "name": f"CPU · {lines[0]} threads" + (f" · {isa}" if isa else ""), "isa": isa}]


DEVICE_PARSERS: dict[str, Callable[..., list[dict[str, Any]]]] = {
    "smi_csv": smi_csv,
    "rocm_smi_json": rocm_smi_json,
    "xpu_smi_json": xpu_smi_json,
    "neuron_json": neuron_json,
    "tpu": tpu,
    "cpu_device": cpu_device,
}


# ---- generic steps --------------------------------------------------------------------------


def os_release(out: Output, **_opts: Any) -> Outcome:
    pretty = re.search(r'^PRETTY_NAME="?([^"\n]+)"?', out.stdout, re.M)
    uname = next((ln for ln in reversed(out.stdout.splitlines()) if ln.strip()), "")
    name = pretty.group(1) if pretty else uname or "unknown"
    return Outcome("pass", name, {"os": name, "kernel": uname})


def cpu(out: Output, **_opts: Any) -> Outcome:
    lines = out.stdout.splitlines()
    cores = int(lines[0]) if lines and lines[0].strip().isdigit() else None
    model = next((ln.split(":", 1)[1].strip() for ln in lines if "Model name" in ln), None)
    summary = " · ".join(p for p in (model, f"{cores} threads" if cores else None) if p) or "unknown"
    return Outcome("pass", summary, {"cpu_model": model, "cpu_threads": cores})


def meminfo(out: Output, **_opts: Any) -> Outcome:
    vals = {m.group(1): int(m.group(2)) * 1024 for m in re.finditer(r"^(\w+):\s+(\d+) kB", out.stdout, re.M)}
    total, avail = vals.get("MemTotal"), vals.get("MemAvailable")
    if not total:
        return Outcome("fail", out.reason() if not out.ok else "couldn't read memory")
    return Outcome(
        "pass", f"{gb(total)} total · {gb(avail)} free", {"memory_total": total, "memory_free": avail}
    )


def df(out: Output, min_free_gb: float | None = None, **_opts: Any) -> Outcome:
    rows = [ln.split() for ln in out.stdout.splitlines()[1:] if ln.strip()]
    if not out.ok or not rows or len(rows[-1]) < 6:
        return Outcome("fail", out.reason() if not out.ok else "couldn't read disk space")
    cols = rows[-1]
    total, free, mount = int(cols[1]), int(cols[3]), cols[5]
    data = {"disk_total": total, "disk_free": free, "disk_mount": mount}
    summary = f"{gb(free)} free of {gb(total)} on {mount}"
    if min_free_gb is not None and free < min_free_gb * 1024**3:
        return Outcome("fail", f"{summary} (under {min_free_gb:.0f} GB)", data)
    return Outcome("pass", summary, data)


def version_line(out: Output, **_opts: Any) -> Outcome:
    line = out.stdout.strip().splitlines()[0].strip() if out.ok and out.stdout.strip() else ""
    if not line:
        return Outcome("fail", out.reason())
    return Outcome("pass", line, {"version": line})


def python(out: Output, min_version: str | None = None, **_opts: Any) -> Outcome:
    py = re.search(r"Python (\d+\.\d+(?:\.\d+)?)", out.stdout + out.stderr)
    uv = re.search(r"uv (\d+\.\d+(?:\.\d+)?)", out.stdout)
    data = {"python": py.group(1) if py else None, "uv": uv.group(1) if uv else None}
    if not py:
        return Outcome("fail", "python3 not found", data)
    summary = f"Python {data['python']}" + (f" · uv {data['uv']}" if uv else " · uv not installed")
    if not at_least(data["python"], min_version):
        return Outcome("fail", f"{summary} (needs {min_version}+)", data)
    return Outcome("pass", summary, data)


def docker_images(out: Output, **_opts: Any) -> Outcome:
    installs = []
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and ":" in parts[0]:
            image, tag = parts[0].rsplit(":", 1)
            installs.append(
                {
                    "method": "docker",
                    "image": image,
                    "version": tag,
                    "id": parts[1],
                    "size": parts[2] if len(parts) > 2 else None,
                }
            )
    summary = ", ".join(f"{i['image']}:{i['version']}" for i in installs) or "none"
    return Outcome("pass", summary, {"installs": installs})


def vllm_python(out: Output, **_opts: Any) -> Outcome:
    installs = []
    for line in out.stdout.splitlines():
        version, _, exe = line.partition("\t")
        if version.strip() and exe.strip():
            installs.append({"method": "python", "version": version.strip(), "python": exe.strip()})
    summary = ", ".join(f"{i['version']} ({i['python']})" for i in installs) or "none"
    return Outcome("pass", summary, {"installs": installs})


def vllm_running(out: Output, **_opts: Any) -> Outcome:
    servers = []
    for line in out.stdout.splitlines():
        kind, _, rest = line.partition("\t")
        if kind == "docker":
            cid, image, ports, name = [*rest.split("\t"), "", "", "", ""][:4]
            servers.append({"kind": "docker", "id": cid, "image": image, "ports": ports, "name": name})
        elif kind == "process" and rest.strip():
            pid, _, args = rest.strip().partition(" ")
            port = re.search(r"--port[ =](\d+)", args)
            servers.append(
                {"kind": "process", "id": pid, "command": args[:300], "ports": port.group(1) if port else ""}
            )
    summary = f"{len(servers)} running" if servers else "none"
    return Outcome("pass", summary, {"servers": servers})


STEP_PARSERS: dict[str, Callable[..., Outcome]] = {
    "os_release": os_release,
    "cpu": cpu,
    "meminfo": meminfo,
    "df": df,
    "version_line": version_line,
    "python": python,
    "docker_images": docker_images,
    "vllm_python": vllm_python,
    "vllm_running": vllm_running,
}
