from __future__ import annotations

import asyncio
import os
import re
from types import SimpleNamespace

import asyncssh
import httpx
import pytest

from frontierlm.modules.gpu import installs, ssh, versions
from frontierlm.modules.gpu.config import parse_config

CONFIG = os.path.join(os.path.dirname(__file__), "..", "..", "..", "configs", "gpu", "machines.yaml")


@pytest.fixture(scope="module")
def cfg():
    with open(CONFIG, encoding="utf-8") as fh:
        return parse_config(fh.read())


def hub(pages: list[list[str]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        names = pages[page - 1]
        nxt = str(request.url.copy_merge_params({"page": page + 1})) if page < len(pages) else None
        results = [
            {"name": n, "last_updated": f"2026-12-{30 - i:02d}T00:00:00Z"} for i, n in enumerate(names)
        ]
        return httpx.Response(200, json={"results": results, "next": nxt})

    return httpx.MockTransport(handler)


# ---- config ------------------------------------------------------------------------------


def test_every_tag_pattern_has_a_version_group(cfg):
    for accel in cfg.accelerators:
        if accel.install.tag_pattern:
            assert "version" in re.compile(accel.install.tag_pattern).groupindex, accel.id
    assert [a.id for a in cfg.accelerators if a.install.python_package] == ["nvidia"]


# ---- published versions ------------------------------------------------------------------


async def test_docker_versions_follow_pages_and_pattern(cfg):
    nv = cfg.accelerator("nvidia")
    pages = [
        ["nightly", "v0.36.0", "v0.36.0-x86_64", "cu135-nightly"],
        ["v0.35.1", "v0.9.2", "v0.36.0", "latest"],
    ]
    async with httpx.AsyncClient(transport=hub(pages)) as client:
        found = await versions.docker_versions(client, cfg.versions, nv.install)
    assert [v["version"] for v in found] == ["0.36.0", "0.35.1", "0.9.2"]
    assert found[0]["tag"] == "v0.36.0"


async def test_rocm_and_intel_tags(cfg):
    rocm = [
        [
            "latest",
            "rocm10.2.0_ubuntu24.04_py3.14-pytorch_2.14.0_vllm-0.32.0",
            "rocm7.14.1_rdna_ubuntu24.04_py3.14_pytorch_2.11_vllm_0.23.0",
            "rocm7.14.1_cdna_ubuntu24.04_py3.14_pytorch_2.11_vllm_0.23.0",
            "rocm7.13.0_gfx1151_ubuntu24.04_py3.13_pytorch_2.10.0_vllm_0.19.1",
        ]
    ]
    async with httpx.AsyncClient(transport=hub(rocm)) as client:
        found = await versions.docker_versions(client, cfg.versions, cfg.accelerator("amd").install)
    assert [(v["version"], v["tag"].split("_")[1]) for v in found] == [
        ("0.32.0", "ubuntu24.04"),
        ("0.23.0", "cdna"),
    ]
    intel = [
        ["0.35.0-torch2.16.0-omix0.6.0-ubuntu24.04-downstream_preview", "latest", "0.21.0-xpu", "0.17.0-xpu"]
    ]
    async with httpx.AsyncClient(transport=hub(intel)) as client:
        found = await versions.docker_versions(client, cfg.versions, cfg.accelerator("intel_xpu").install)
    assert [v["tag"] for v in found] == ["0.21.0-xpu", "0.17.0-xpu"]


async def test_images_outside_docker_hub_take_a_typed_tag(cfg):
    async with httpx.AsyncClient(transport=hub([[]])) as client:
        with pytest.raises(versions.NotListed):
            await versions.docker_versions(client, cfg.versions, cfg.accelerator("aws_neuron").install)
    assert versions.on_docker_hub("vllm/vllm-openai") and not versions.on_docker_hub("vault.habana.ai/x/y")


async def test_pypi_skips_prereleases_and_yanked(cfg):
    releases = {
        "0.9.2": [{"upload_time_iso_8601": "2026-07-01T00:00:00Z"}],
        "0.10.0rc1": [{"upload_time_iso_8601": "2026-08-01T00:00:00Z"}],
        "0.9.1": [{"yanked": True}],
        "0.8.5.post1": [{"upload_time_iso_8601": "2026-05-01T00:00:00Z"}],
        "0.10.0": [{"upload_time_iso_8601": "2026-08-10T00:00:00Z"}],
        "0.7.0": [],
    }
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"releases": releases}))
    async with httpx.AsyncClient(transport=transport) as client:
        found = await versions.pypi_versions(client, cfg.versions, "vllm")
    assert [v["version"] for v in found] == ["0.10.0", "0.9.2", "0.8.5.post1"]


# ---- methods and commands ----------------------------------------------------------------


def _machine(accel: str, *, docker: bool = True, python: bool = True, workspace: str = "~/frontierlm"):
    methods = [
        {"id": "docker", "available": docker, "missing": [] if docker else ["docker"]},
        {"id": "python", "available": python, "missing": [] if python else ["python"]},
    ]
    facts = {"accelerators": [{"id": accel, "fallback": accel == "cpu"}], "install_methods": methods}
    return SimpleNamespace(
        facts={**facts, "recommended_install": "docker" if docker else "python"}, workspace=workspace
    )


def test_method_support_per_accelerator(cfg):
    nv = installs.method_support(cfg, _machine("nvidia"), cfg.accelerator("nvidia"))
    assert [(m["id"], m["available"], m["recommended"]) for m in nv] == [
        ("docker", True, True),
        ("python", True, False),
    ]
    amd = {m["id"]: m for m in installs.method_support(cfg, _machine("amd"), cfg.accelerator("amd"))}
    assert not amd["python"]["available"] and "Docker image" in amd["python"]["missing"][0]
    no_docker = {
        m["id"]: m
        for m in installs.method_support(cfg, _machine("nvidia", docker=False), cfg.accelerator("nvidia"))
    }
    assert no_docker["python"]["recommended"] and not no_docker["docker"]["available"]
    assert installs.primary_accelerator(cfg, _machine("amd").facts).id == "amd"


def test_install_commands_are_quoted(cfg):
    m = _machine("nvidia")
    nv = cfg.accelerator("nvidia")
    py = SimpleNamespace(method="python", target=installs.env_path(m.workspace, "0.9.2"), version="0.9.2")
    cmd = installs.render(cfg, cfg.install.python.command, m, py, nv)
    assert '"$HOME"/frontierlm/envs/vllm-0.9.2' in cmd and "vllm==0.9.2 --torch-backend=auto" in cmd
    assert "--python 3.12" in cmd and "https://astral.sh/uv/install.sh" in cmd
    verify = installs.render(cfg, cfg.install.python.verify, m, py, nv)
    assert verify.startswith('"$HOME"/frontierlm/envs/vllm-0.9.2/bin/python -c')
    dk = SimpleNamespace(method="docker", target="vllm/vllm-openai:v0.9.2", version="0.9.2")
    assert (
        installs.render(cfg, cfg.install.docker.command, m, dk, nv) == "docker pull vllm/vllm-openai:v0.9.2"
    )
    assert installs.render(cfg, cfg.install.docker.verify, m, dk, nv).endswith(
        "'{{.Id}}' vllm/vllm-openai:v0.9.2"
    )
    for bad in ("0.9.2;reboot", "$(id)", "a b", "-rf"):
        assert not installs._TAG.match(bad)


def test_display_version_and_trim(cfg):
    amd = cfg.accelerator("amd")
    assert (
        installs.display_version(amd, "rocm10.2.0_ubuntu24.04_py3.14-pytorch_2.14.0_vllm-0.32.0") == "0.32.0"
    )
    assert installs.display_version(amd, "custom-tag") == "custom-tag"
    assert installs.trim("x" * 50, 20).endswith("x" * 20) and "trimmed" in installs.trim("x" * 50, 20)


# ---- running a job over SSH: real shell, cancel by process group ------------------------


@pytest.fixture
async def shell_sshd():
    host_key = asyncssh.generate_private_key("ssh-ed25519")
    client_key = asyncssh.generate_private_key("ssh-ed25519")

    class Server(asyncssh.SSHServer):
        def begin_auth(self, username: str) -> bool:
            return True

        def public_key_auth_supported(self) -> bool:
            return True

        def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
            return key.export_public_key() == client_key.export_public_key()

    async def handle(process: asyncssh.SSHServerProcess) -> None:
        proc = await asyncio.create_subprocess_shell(
            process.command or "true", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
        assert proc.stdout
        while chunk := await proc.stdout.read(1024):
            process.stdout.write(chunk.decode())
        process.exit(await proc.wait())

    server = await asyncssh.listen(
        "127.0.0.1",
        0,
        server_host_keys=[host_key],
        process_factory=handle,
        server_factory=Server,
        config=None,
    )
    port = server.sockets[0].getsockname()[1]
    target = ssh.Target(
        "127.0.0.1",
        port,
        "me",
        host_key.export_public_key().decode(),
        client_key.export_private_key().decode(),
    )
    yield target
    server.close()
    await server.wait_closed()


async def test_job_streams_output_and_reports_its_process_group(cfg, shell_sshd):
    chunks: list[str] = []

    async def collect(c: str) -> None:
        chunks.append(c)

    async with ssh.connect(shell_sshd, cfg.ssh) as conn:
        code = await ssh.stream(conn, ssh.job_command("echo one; echo two >&2; exit 3"), collect, 20)
    text = "".join(chunks)
    assert code == 3
    assert text.startswith(ssh.PGID_MARKER) and "one" in text and "two" in text


async def test_job_can_be_cancelled(cfg, shell_sshd):
    seen: list[str] = []
    pgid: list[int] = []
    started_job = asyncio.Event()

    async with ssh.connect(shell_sshd, cfg.ssh) as conn:

        async def collect(c: str) -> None:
            seen.append(c)
            for line in c.splitlines():
                if line.startswith(ssh.PGID_MARKER):
                    pgid.append(int(line[len(ssh.PGID_MARKER) :]))
                    started_job.set()

        async def cancel_soon() -> None:
            await started_job.wait()
            await asyncio.sleep(0.3)
            await ssh.run(conn, ssh.kill_command(pgid[0]), 10)

        task = asyncio.create_task(cancel_soon())
        started = asyncio.get_running_loop().time()
        code = await ssh.stream(conn, ssh.job_command("echo start; sleep 30; echo never"), collect, 20)
        await task
    assert asyncio.get_running_loop().time() - started < 10
    assert code != 0 and "never" not in "".join(seen)
