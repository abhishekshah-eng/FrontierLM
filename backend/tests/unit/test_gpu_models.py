from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from frontierlm.core.errors import ValidationError
from frontierlm.modules.gpu import hub, model_store
from frontierlm.modules.gpu.config import parse_config

CONFIG = os.path.join(os.path.dirname(__file__), "..", "..", "..", "configs", "gpu", "machines.yaml")
needs_tools = pytest.mark.skipif(
    not (shutil.which("curl") and shutil.which("sha256sum")), reason="curl/sha256sum"
)


@pytest.fixture(scope="module")
def cfg():
    with open(CONFIG, encoding="utf-8") as fh:
        return parse_config(fh.read())


def sib(name: str, size: int = 10, sha: str | None = None) -> dict:
    s = {"rfilename": name, "size": size}
    if sha:
        s["lfs"] = {"sha256": sha, "size": size}
    return s


# ---- choosing files ------------------------------------------------------------------------


def test_select_prefers_safetensors_and_skips_extras(cfg):
    siblings = [
        sib("config.json"),
        sib("tokenizer.json"),
        sib("tokenizer_config.json"),
        sib("model-00001-of-00002.safetensors", 100, "a" * 64),
        sib("model-00002-of-00002.safetensors", 100, "b" * 64),
        sib("model.safetensors.index.json"),
        sib("pytorch_model.bin", 200),
        sib("original/consolidated.00.pth", 200),
        sib("README.md"),
        sib(".gitattributes"),
        sib("../escape.json"),
    ]
    files, fmt, warnings = hub.select_files(siblings, cfg.models)
    names = [f["name"] for f in files]
    assert fmt == "safetensors" and not warnings
    assert "pytorch_model.bin" not in names and "original/consolidated.00.pth" not in names
    assert "README.md" not in names and ".gitattributes" not in names and "../escape.json" not in names
    assert {"config.json", "tokenizer.json", "model.safetensors.index.json"} <= set(names)
    assert next(f for f in files if f["name"].startswith("model-00001"))["sha256"] == "a" * 64


def test_select_warns_for_gguf_only_and_keeps_bin(cfg):
    files, fmt, warnings = hub.select_files([sib("config.json"), sib("q4.gguf")], cfg.models)
    assert fmt == "none" and "gguf" in warnings[0]
    files, fmt, _ = hub.select_files([sib("config.json"), sib("pytorch_model.bin", 5)], cfg.models)
    assert fmt == "bin" and [f["name"] for f in files] == ["config.json", "pytorch_model.bin"]


def test_repo_and_revision_validation():
    assert hub.validate_repo(" Qwen/Qwen2.5-7B-Instruct ") == "Qwen/Qwen2.5-7B-Instruct"
    assert hub.validate_repo("https://huggingface.co/Qwen/Qwen3-8B/tree/main") == "Qwen/Qwen3-8B"
    for bad in ("qwen", "a/b/c", "../x/y", "a/b;rm", "a/$(id)"):
        with pytest.raises(ValidationError):
            hub.validate_repo(bad)
    assert hub.validate_revision("") == "main"
    with pytest.raises(ValidationError):
        hub.validate_revision("main;id")


async def test_lookup_reads_repo_and_flags_gated(cfg):
    def handler(req: httpx.Request) -> httpx.Response:
        if "/api/models/" in req.url.path:
            return httpx.Response(
                200,
                json={
                    "sha": "c0ffee" * 6 + "abcd",
                    "gated": "manual",
                    "cardData": {"license": "llama3.1"},
                    "safetensors": {"total": 8_030_261_248},
                    "siblings": [sib("config.json"), sib("model.safetensors", 16_000, "f" * 64)],
                },
            )
        return httpx.Response(403)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        info = await hub.lookup(client, cfg.models, "meta-llama/Llama-3.1-8B-Instruct", "main", None)
    assert (
        info["sha"].startswith("c0ffee")
        and info["license"] == "llama3.1"
        and info["parameters"] == 8_030_261_248
    )
    assert info["access"] is False and "gated" in info["warnings"][0]
    assert info["total_bytes"] == 16_010


async def test_lookup_not_found(cfg):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as client:
        with pytest.raises(ValidationError, match="wasn't found"):
            await hub.lookup(client, cfg.models, "nobody/nothing", "main", None)


def test_download_dir_is_pinned_and_safe(cfg):
    d = model_store.download_dir(cfg.models, "~/frontierlm", "Qwen/Qwen2.5-0.5B-Instruct", "7ae5576")
    assert d == "~/frontierlm/models/Qwen/Qwen2.5-0.5B-Instruct/7ae5576"


# ---- the download script, run for real against a local "hub" -------------------------------


class _Hub(BaseHTTPRequestHandler):
    files: dict[str, bytes] = {}
    auth: list[str | None] = []

    def do_GET(self) -> None:
        self.auth.append(self.headers.get("Authorization"))
        body = self.files.get(self.path.split("/resolve/abc123/", 1)[-1])
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        start = 0
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            start = int(rng[6:].split("-")[0])
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        self.wfile.write(body[start:])

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def local_hub():
    weights = os.urandom(300_000)
    _Hub.files = {"config.json": b'{"architectures": ["LlamaForCausalLM"]}', "sub/model.safetensors": weights}
    _Hub.auth = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Hub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", weights
    server.shutdown()


def _files(weights: bytes, sha: str | None = None) -> list[dict]:
    return [
        {"name": "config.json", "size": len(_Hub.files["config.json"]), "sha256": None},
        {
            "name": "sub/model.safetensors",
            "size": len(weights),
            "sha256": sha or hashlib.sha256(weights).hexdigest(),
        },
    ]


def _run(script: str, home: Path, stdin: str = "\n") -> subprocess.CompletedProcess[str]:
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    return subprocess.run(
        ["sh", "-c", script], input=stdin, capture_output=True, text=True, env=env, timeout=60
    )


@needs_tools
def test_download_script_fetches_verifies_and_resumes(cfg, local_hub, tmp_path):
    url, weights = local_hub
    ms = cfg.models.model_copy(update={"huggingface_endpoint": url, "disk_headroom_gb": 0})
    path = "~/fl/models/org/tiny/abc123"
    script = model_store.download_script(ms, path, "org/tiny", "abc123", _files(weights))
    first = _run(script, tmp_path, "hf_secret_token\n")
    assert first.returncode == 0, first.stderr
    dest = tmp_path / "fl/models/org/tiny/abc123"
    assert (dest / "sub/model.safetensors").read_bytes() == weights
    assert "Checksums match." in first.stdout and "hf_secret_token" not in first.stdout + first.stderr
    assert set(_Hub.auth) == {"Bearer hf_secret_token"}
    marker = json.loads((dest / ".frontierlm.json").read_text())
    assert marker == {"repo_id": "org/tiny", "commit": "abc123", "files": 2, "by": "frontierlm"}

    (dest / "sub/model.safetensors").write_bytes(weights[:1000])  # a partial file resumes
    _Hub.auth = []
    again = _run(script, tmp_path)
    assert again.returncode == 0, again.stderr
    assert "already downloaded" in again.stdout and (dest / "sub/model.safetensors").read_bytes() == weights
    assert _Hub.auth == [None]  # only the partial file was fetched, and with no token none is sent


@needs_tools
def test_download_script_rejects_a_bad_checksum(cfg, local_hub, tmp_path):
    url, weights = local_hub
    ms = cfg.models.model_copy(update={"huggingface_endpoint": url, "disk_headroom_gb": 0})
    script = model_store.download_script(ms, "~/m", "org/tiny", "abc123", _files(weights, sha="0" * 64))
    out = _run(script, tmp_path)
    assert out.returncode != 0 and "FAILED" in out.stdout + out.stderr


@needs_tools
def test_download_script_stops_when_disk_is_short(cfg, local_hub, tmp_path):
    url, weights = local_hub
    ms = cfg.models.model_copy(update={"huggingface_endpoint": url, "disk_headroom_gb": 10**6})
    out = _run(model_store.download_script(ms, "~/m", "org/tiny", "abc123", _files(weights)), tmp_path)
    assert out.returncode == 28 and "Not enough disk" in out.stderr


# ---- finding models already on a machine --------------------------------------------------


def _model_dir(d: Path, arch: str) -> None:
    d.mkdir(parents=True)
    (d / "config.json").write_text(json.dumps({"architectures": [arch], "num_hidden_layers": 2}, indent=2))
    (d / "model.safetensors").write_bytes(b"x" * 100)


def test_scan_finds_downloads_and_hf_cache(cfg, tmp_path):
    _model_dir(tmp_path / "frontierlm/models/org/mine/abc123", "LlamaForCausalLM")
    (tmp_path / "frontierlm/models/org/mine/abc123/.frontierlm.json").write_text(
        json.dumps({"repo_id": "org/mine", "commit": "abc123", "by": "frontierlm"})
    )
    blobs = tmp_path / ".cache/huggingface/hub/models--Qwen--Qwen3-8B/blobs"
    snap = tmp_path / ".cache/huggingface/hub/models--Qwen--Qwen3-8B/snapshots/0123abcd"
    _model_dir(blobs, "Qwen3ForCausalLM")
    snap.mkdir(parents=True)
    for name in ("config.json", "model.safetensors"):
        (snap / name).symlink_to(blobs / name)
    (tmp_path / "frontierlm/models/tokenizer-only").mkdir(parents=True)
    (tmp_path / "frontierlm/models/tokenizer-only/config.json").write_text("{}")

    out = _run(model_store.scan_script(cfg, "~/frontierlm"), tmp_path)
    assert out.returncode == 0, out.stderr
    found = {f["repo_id"]: f for f in model_store.parse_scan(out.stdout) if f["repo_id"]}
    assert found["org/mine"]["by_frontierlm"] and found["org/mine"]["architecture"] == "LlamaForCausalLM"
    assert found["Qwen/Qwen3-8B"]["commit"] == "0123abcd" and found["Qwen/Qwen3-8B"]["size"] >= 100
    assert not any("tokenizer-only" in f["path"] for f in model_store.parse_scan(out.stdout))


def test_inspect_folder(cfg, tmp_path):
    _model_dir(tmp_path / "data/llama", "LlamaForCausalLM")
    out = _run(model_store.inspect_script(str(tmp_path / "data/llama")), tmp_path)
    info = model_store.parse_inspect(out.stdout, cfg.models)
    assert info["config"]["architectures"] == ["LlamaForCausalLM"]
    assert {"name": "model.safetensors", "size": 100} in info["files"]
    missing = _run(model_store.inspect_script(str(tmp_path / "nope")), tmp_path)
    assert missing.returncode == 2 and "doesn't exist" in missing.stderr
    (tmp_path / "data/empty").mkdir()
    (tmp_path / "data/empty/config.json").write_text("{}")
    with pytest.raises(ValidationError, match="No weight files"):
        model_store.parse_inspect(
            _run(model_store.inspect_script(str(tmp_path / "data/empty")), tmp_path).stdout, cfg.models
        )
