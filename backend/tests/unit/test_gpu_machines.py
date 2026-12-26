from __future__ import annotations

import asyncio
import os
import shlex

import asyncssh
import pytest

from frontierlm.core.errors import ValidationError
from frontierlm.modules.gpu import parsers, ssh
from frontierlm.modules.gpu.checks import MachineCheck, glob_path, render, shell_path, validate_workspace
from frontierlm.modules.gpu.config import parse_config
from frontierlm.modules.gpu.parsers import Output

CONFIG = os.path.join(os.path.dirname(__file__), "..", "..", "..", "configs", "gpu", "machines.yaml")


@pytest.fixture(scope="module")
def cfg():
    with open(CONFIG, encoding="utf-8") as fh:
        return parse_config(fh.read())


NVIDIA_CSV = (
    "0, NVIDIA H100 80GB HBM3, GPU-aaa, 81559, 3, 81080, 550.54.15, 9.0, 0\n"
    "1, NVIDIA H100 80GB HBM3, GPU-bbb, 81559, 3, 81080, 550.54.15, 9.0, 0\n"
)
NVIDIA_SMI = "| NVIDIA-SMI 550.54.15   Driver Version: 550.54.15   CUDA Version: 12.4 |"
ROCM_JSON = (
    '{"card0": {"Card Series": "AMD Instinct MI300X", "Unique ID": "0x1",'
    ' "VRAM Total Memory (B)": "206141652992", "VRAM Total Used Memory (B)": "1073741824"}}'
)
DF = (
    "Filesystem 1-blocks Used Available Capacity Mounted on\n"
    "/dev/nvme0n1p1 2000000000000 500000000000 1500000000000 25% /\n"
)
MEMINFO = "MemTotal:       2113574912 kB\nMemAvailable:   2000000000 kB\n"


def machine(**overrides: tuple[str, int]):
    """A fake machine: (needle in the command) → (stdout, exit status); unknown commands → 127."""
    table = {
        "os-release": ('PRETTY_NAME="Ubuntu 22.04.4 LTS"\n\nLinux 5.15.0 x86_64', 0),
        "lscpu": ("224\nModel name:  Intel(R) Xeon(R) Platinum 8480+", 0),
        "/proc/meminfo": (MEMINFO, 0),
        "--query-gpu": (NVIDIA_CSV, 0),
        "nvidia-smi": (NVIDIA_SMI, 0),
        "df -PB1": (DF, 0),
        "json .Runtimes": (
            '{"nvidia":{"path":"nvidia-container-runtime"},"runc":{}}\n/usr/bin/nvidia-ctk',
            0,
        ),
        "docker version": ("27.1.1", 0),
        "python3 --version": ("Python 3.10.12\nuv 0.4.18", 0),
        "docker images": ("vllm/vllm-openai:v0.9.2\tabc123\t20GB", 0),
        "importlib.metadata": ("0.8.5\t/home/ubuntu/venv/bin/python", 0),
        "ps -eo": ("", 0),
        "/proc/cpuinfo": ("224\navx512f", 0),
    }
    table.update(overrides)
    seen: list[str] = []

    async def run(command: str) -> Output:
        assert command.startswith("LC_ALL=C sh -lc ")
        inner = shlex.split(command)[-1]
        seen.append(inner)
        for needle in sorted(table, key=len, reverse=True):
            if needle in inner:
                out, code = table[needle]
                return Output(out, "" if code == 0 else f"{needle}: failed", code)
        return Output("", "sh: not found", 127)

    run.seen = seen  # type: ignore[attr-defined]
    return run


MISSING = ("", 127)


# ---- config and command safety -------------------------------------------------------------


def test_config_loads_every_accelerator(cfg):
    ids = [a.id for a in cfg.accelerators]
    assert {"nvidia", "amd", "intel_gaudi", "intel_xpu", "google_tpu", "aws_neuron", "cpu"} <= set(ids)
    assert [a.id for a in cfg.accelerators if a.fallback] == ["cpu"]
    assert all(c.builtin or c.command for c in cfg.checks)


def test_workspace_validation():
    assert validate_workspace("~/frontierlm/") == "~/frontierlm"
    assert validate_workspace("/data/fl") == "/data/fl"
    for bad in ("frontierlm", "~/a b", "/data/$(rm -rf ~)", "~/../etc", "/x;id", "~/a'b"):
        with pytest.raises(ValidationError):
            validate_workspace(bad)


def test_paths_are_quoted_but_home_expands():
    assert shell_path("~/frontier lm") == "\"$HOME\"/'frontier lm'"
    assert shell_path("/data/fl") == "/data/fl"
    assert glob_path("~/miniconda3/envs/*/bin/python", "~/fl") == "$HOME/miniconda3/envs/*/bin/python"
    assert glob_path("{workspace}/envs/*/bin/python", "/data/fl") == "/data/fl/envs/*/bin/python"
    with pytest.raises(ValidationError):
        glob_path("~/x;reboot", "~/fl")


def test_render_fills_placeholders(cfg):
    disk = render(cfg.check("disk").command, cfg, "~/frontierlm")
    assert 'p="$HOME"/frontierlm;' in disk
    docker = render(cfg.check("docker").command, cfg, "~/frontierlm")
    assert docker == "docker version --format '{{.Server.Version}}'"
    pythons = render(cfg.check("vllm_python").command, cfg, "~/frontierlm")
    assert "$HOME/frontierlm/envs/*/bin/python" in pythons and "{" not in pythons.split("import")[0]


# ---- device parsers ------------------------------------------------------------------------


def test_nvidia_csv(cfg):
    nv = cfg.accelerator("nvidia")
    devices = parsers.smi_csv(Output(NVIDIA_CSV), nv.columns, nv.memory_unit)
    assert len(devices) == 2
    d = devices[0]
    assert d["name"] == "NVIDIA H100 80GB HBM3" and d["compute_capability"] == 9.0
    assert d["memory_total"] == 81559 * 1024**2 and d["driver"] == "550.54.15"
    assert [f.feature for f in nv.features if f.applies(d)] == ["fp16", "bf16", "fp8"]
    t4 = {**d, "name": "Tesla T4", "compute_capability": 7.5}
    assert [f.feature for f in nv.features if f.applies(t4)] == ["fp16"]


def test_rocm_json(cfg):
    devices = parsers.rocm_smi_json(Output(ROCM_JSON))
    assert devices[0]["name"] == "AMD Instinct MI300X"
    assert devices[0]["memory_total"] == 206141652992
    assert devices[0]["memory_free"] == 206141652992 - 1073741824
    amd = cfg.accelerator("amd")
    assert [f.feature for f in amd.features if f.applies({**devices[0], "arch": "gfx942"})] == [
        "fp16",
        "bf16",
        "fp8",
    ]
    assert [f.feature for f in amd.features if f.applies({**devices[0], "arch": "gfx908"})] == ["fp16"]


def test_other_vendors(cfg):
    gaudi = cfg.accelerator("intel_gaudi")
    hl = parsers.smi_csv(Output("0, HL-325L, 01P0-HL3, 131072, 0, 131072, 1.19.0\n"), gaudi.columns, "MiB")
    assert hl[0]["memory_total"] == 128 * 1024**3
    assert [f.feature for f in gaudi.features if f.applies(hl[0])] == ["bf16", "fp8"]
    xpu = parsers.xpu_smi_json(
        Output(
            '{"device_list":[{"device_id":0,"device_name":"Intel(R) Data Center GPU Max 1550",'
            '"memory_physical_size_byte":"137438953472"}]}'
        )
    )
    assert xpu[0]["name"].endswith("Max 1550") and xpu[0]["memory_total"] == 137438953472
    neuron = parsers.neuron_json(Output('[{"neuron_device":0,"nc_count":2,"memory_size":34359738368}]'))
    assert neuron[0]["memory_total"] == 32 * 1024**3 and neuron[0]["cores"] == 2
    assert len(parsers.tpu(Output("v5litepod-4\n/dev/vfio/0\n/dev/vfio/1\n/dev/vfio/2\n/dev/vfio/3"))) == 4
    assert parsers.tpu(Output("\n/dev/accel/accel0")) == []  # a laptop NPU isn't a TPU
    assert parsers.cpu_device(Output("16\navx512f"))[0]["isa"] == "avx512f"


def test_generic_parsers():
    assert parsers.df(Output(DF), min_free_gb=50).status == "pass"
    low = parsers.df(Output(DF), min_free_gb=5000)
    assert low.status == "fail" and "under 5000 GB" in low.summary
    assert parsers.meminfo(Output(MEMINFO)).data["memory_total"] == 2113574912 * 1024
    assert parsers.python(Output("Python 3.8.10\nuv: not installed"), min_version="3.10").status == "fail"
    assert parsers.version_line(
        Output("", "permission denied while trying to connect to the Docker daemon", 1)
    ).summary.startswith("permission denied")
    run = parsers.vllm_running(
        Output(
            "docker\tc1\tvllm/vllm-openai:v0.9.2\t0.0.0.0:8000->8000/tcp\tqwen\n"
            "process\t4242 python -m vllm.entrypoints.openai.api_server --port 8001"
        )
    )
    assert [s["ports"] for s in run.data["servers"]] == ["0.0.0.0:8000->8000/tcp", "8001"]


# ---- the whole check -----------------------------------------------------------------------


async def test_nvidia_machine_is_ready(cfg):
    run = machine()
    report = await MachineCheck(run, cfg, "~/frontierlm").run_all()
    steps = {s.id: s for s in report.steps}
    assert report.status == "ready", [(s.id, s.status, s.summary) for s in report.steps]
    assert steps["accelerators"].summary.startswith("2 × NVIDIA H100 80GB HBM3")
    assert steps["runtime"].summary == "CUDA 12.4"
    f = report.facts
    assert f["device_count"] == 2 and f["accelerators"][0]["id"] == "nvidia"
    assert f["recommended_install"] == "docker"
    assert {(i["method"], i["version"]) for i in f["vllm_installs"]} == {
        ("docker", "0.9.2"),
        ("python", "0.8.5"),
    }
    assert next(i for i in f["vllm_installs"] if i["method"] == "docker")["tag"] == "v0.9.2"
    assert not any("/proc/cpuinfo" in c for c in run.seen)  # no fallback when a GPU is found


async def test_amd_machine(cfg):
    run = machine(
        **{
            "--query-gpu": MISSING,
            "nvidia-smi": MISSING,
            "rocm-smi": (ROCM_JSON, 0),
            "rocminfo": ("gfx942", 0),
            ".info/version": ("6.2.1", 0),
            "/dev/kfd": ("/dev/dri\n/dev/kfd\nubuntu video render docker", 0),
            "docker images": ("rocm/vllm:latest\tdef456\t30GB", 0),
        }
    )
    report = await MachineCheck(run, cfg, "~/frontierlm").run_all()
    family = report.facts["accelerators"][0]
    assert family["id"] == "amd" and family["devices"][0]["features"] == ["fp16", "bf16", "fp8"]
    assert report.facts["runtimes"][0]["version"] == "6.2.1"
    assert report.status == "ready"


async def test_cpu_only_machine_warns(cfg):
    run = machine(**{"--query-gpu": MISSING, "nvidia-smi": MISSING, "json .Runtimes": ("{}", 0)})
    report = await MachineCheck(run, cfg, "~/frontierlm").run_all()
    steps = {s.id: s for s in report.steps}
    assert steps["accelerators"].status == "warn" and "only small models" in steps["accelerators"].summary
    assert steps["runtime"].status == "skip"
    assert report.status == "warning"


async def test_old_driver_and_no_docker(cfg):
    run = machine(
        **{
            "nvidia-smi": ("CUDA Version: 11.8", 0),
            "docker version": ("", 127),
            "json .Runtimes": ("", 127),
            "docker images": ("", 0),
        }
    )
    report = await MachineCheck(run, cfg, "~/frontierlm").run_all()
    steps = {s.id: s for s in report.steps}
    assert steps["runtime"].status == "fail" and "needs 12.0+" in steps["runtime"].summary
    assert steps["docker"].status == "fail" and steps["docker"].fix
    assert report.status == "warning"
    assert report.facts["recommended_install"] == "python"


async def test_no_accelerator_at_all_is_unusable(cfg):
    run = machine(**{"--query-gpu": MISSING, "nvidia-smi": MISSING, "/proc/cpuinfo": ("", 1)})
    report = await MachineCheck(run, cfg, "~/frontierlm").run_all()
    assert report.status == "unusable"
    acc = next(s for s in report.steps if s.id == "accelerators")
    assert acc.fix and acc.data["not_found"]["nvidia"] == "command not found"


# ---- real SSH, in-process server -----------------------------------------------------------


class _Server(asyncssh.SSHServer):
    def __init__(self, authorized: asyncssh.SSHKey) -> None:
        self.authorized = authorized

    def begin_auth(self, username: str) -> bool:
        return True

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        return username == "ubuntu" and key.export_public_key() == self.authorized.export_public_key()


@pytest.fixture
async def sshd():
    host_key = asyncssh.generate_private_key("ssh-ed25519")
    client_key = asyncssh.generate_private_key("ssh-ed25519")
    fake = machine()

    async def handle(process: asyncssh.SSHServerProcess) -> None:
        out = await fake(process.command or "")
        process.stdout.write(out.stdout)
        process.stderr.write(out.stderr)
        process.exit(out.exit_status or 0)

    server = await asyncssh.listen(
        "127.0.0.1",
        0,
        server_host_keys=[host_key],
        process_factory=handle,
        server_factory=lambda: _Server(client_key),
        config=None,
    )
    port = server.sockets[0].getsockname()[1]
    yield port, host_key, client_key
    server.close()
    await server.wait_closed()


async def test_ssh_pins_host_key_and_runs_the_check(cfg, sshd):
    port, host_key, client_key = sshd
    scanned = await ssh.fetch_host_key("127.0.0.1", port, cfg.ssh)
    assert scanned.fingerprint == host_key.get_fingerprint("sha256")

    pem, fingerprint = ssh.normalize_private_key(client_key.export_private_key().decode())
    assert fingerprint == client_key.get_fingerprint("sha256")
    target = ssh.Target("127.0.0.1", port, "ubuntu", scanned.public_key, pem)
    async with ssh.connect(target, cfg.ssh) as conn:

        async def runner(cmd: str) -> Output:
            return await ssh.run(conn, cmd, 10)

        report = await MachineCheck(runner, cfg, "~/frontierlm").run_all()
    assert report.status == "ready" and report.facts["device_count"] == 2


async def test_ssh_rejects_changed_host_key_and_bad_login(cfg, sshd):
    port, _, client_key = sshd
    impostor = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode()
    pem = client_key.export_private_key().decode()
    with pytest.raises(ValidationError, match="host key doesn't match"):
        async with ssh.connect(ssh.Target("127.0.0.1", port, "ubuntu", impostor, pem), cfg.ssh):
            pass
    real = (await ssh.fetch_host_key("127.0.0.1", port, cfg.ssh)).public_key
    stranger = asyncssh.generate_private_key("ssh-ed25519").export_private_key().decode()
    with pytest.raises(ValidationError, match="refused the login"):
        async with ssh.connect(ssh.Target("127.0.0.1", port, "ubuntu", real, stranger), cfg.ssh):
            pass


def test_encrypted_key_needs_its_passphrase():
    key = asyncssh.generate_private_key("ssh-ed25519")
    locked = key.export_private_key(passphrase="s3cret").decode()
    with pytest.raises(ValidationError, match="passphrase"):
        ssh.normalize_private_key(locked)
    unlocked, _ = ssh.normalize_private_key(locked, "s3cret")
    assert "ENCRYPTED" not in unlocked and asyncssh.import_private_key(unlocked)


async def test_unreachable_host_is_explained(cfg):
    with pytest.raises(ValidationError, match=r"refused the connection|couldn't reach"):
        await asyncio.wait_for(ssh.fetch_host_key("127.0.0.1", 1, cfg.ssh), 10)
