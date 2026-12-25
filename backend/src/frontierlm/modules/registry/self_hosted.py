"""Self-hosted model servers: anything that speaks the OpenAI Chat Completions API (vLLM, SGLang,
TGI, Ollama, llama.cpp…), running on GPUs you manage. You give the server's URL; FrontierLM lists
the models it serves, checks it is healthy and which engine it is, and benchmarks it like any API.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from frontierlm.core.errors import ValidationError

ENGINES = ["vLLM", "SGLang", "TGI", "Ollama", "llama.cpp", "Other"]

# Hugging Face organisations → the developer key the rest of the app uses (logos, filters)
_ORG_DEVELOPER = {
    "qwen": "alibaba",
    "meta-llama": "meta",
    "facebook": "meta",
    "google": "google",
    "mistralai": "mistral",
    "deepseek-ai": "deepseek",
    "microsoft": "microsoft",
    "nvidia": "nvidia",
    "moonshotai": "moonshot",
    "zai-org": "zhipu",
    "thudm": "zhipu",
    "minimaxai": "minimax",
    "openai": "openai",
    "ibm-granite": "ibm",
    "allenai": "ai2",
    "huggingfacetb": "huggingface",
    "coherelabs": "cohere",
    "cohereforai": "cohere",
    "xai-org": "xai",
}
# …or, without an organisation (Ollama tags like 'llama3.2:1b'), from the model name
_NAME_DEVELOPER = [
    (r"qwen|qwq", "alibaba"),
    (r"llama", "meta"),
    (r"gemma|gemini", "google"),
    (r"mistral|mixtral|magistral|devstral|codestral|ministral", "mistral"),
    (r"deepseek", "deepseek"),
    (r"\bphi", "microsoft"),
    (r"nemotron", "nvidia"),
    (r"kimi", "moonshot"),
    (r"glm", "zhipu"),
    (r"gpt-oss", "openai"),
    (r"granite", "ibm"),
    (r"olmo", "ai2"),
    (r"smollm", "huggingface"),
]


def normalize_url(url: str) -> str:
    """'http://host:8000' → 'http://host:8000/v1' (the OpenAI API's root); a path is kept as given."""
    parts = urlsplit(url.strip().rstrip("/"))
    path = parts.path.rstrip("/")
    if not path:
        path = "/v1"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def server_root(api_url: str) -> str:
    """The server itself, where health and version live: 'http://host:8000/v1' → 'http://host:8000'."""
    return re.sub(r"/v1/?$", "", api_url.rstrip("/"))


def developer_of(model_id: str) -> str:
    """Who made the model, from its Hugging Face id ('Qwen/Qwen3-8B' → 'alibaba')."""
    mid = model_id.strip()
    if "/" in mid:
        org = mid.split("/", 1)[0].lower()
        if org in _ORG_DEVELOPER:
            return _ORG_DEVELOPER[org]
    name = mid.rsplit("/", 1)[-1].lower()
    for pattern, dev in _NAME_DEVELOPER:
        if re.search(pattern, name):
            return dev
    return mid.split("/", 1)[0].lower()[:50] if "/" in mid else "self-hosted"


def unreachable(url: str, exc: Exception) -> str:
    """Why a server can't be reached, in words, with the usual fixes."""
    host = urlsplit(url).hostname or url
    if isinstance(exc, httpx.TimeoutException):
        why = "it didn't answer in time"
    elif isinstance(exc, httpx.ConnectError):
        why = "the connection was refused or the host wasn't found"
    else:
        why = type(exc).__name__
    tip = (
        " FrontierLM runs in Docker, where 'localhost' is the container itself: use "
        "host.docker.internal for a server on this machine."
        if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1")
        else " Check the server is running, the port is open and the URL is right."
    )
    return f"couldn't reach {host}: {why}.{tip}"


def explain(api_url: str, code: str, message: str) -> str:
    """A failed test request, in words a person running the server can act on."""
    if code in ("NETWORK_ERROR", "TIMEOUT"):
        exc: Exception = httpx.ConnectTimeout(message) if code == "TIMEOUT" else httpx.ConnectError(message)
        return unreachable(api_url, exc)
    if code == "AUTH_FAILED":
        return "the server rejected the API key (or needs one: was it started with --api-key?)"
    if code == "MODEL_NOT_FOUND":
        return f"the server doesn't serve this model: load the list and pick one. ({message})"
    return message


def _headers(api_key: str | None) -> dict[str, str]:
    return {"authorization": f"Bearer {api_key}"} if api_key else {}


async def list_models(http: httpx.AsyncClient, api_url: str, api_key: str | None) -> list[dict[str, Any]]:
    """The models the server serves (GET /v1/models), with vLLM's context length when given."""
    try:
        r = await http.get(f"{api_url}/models", headers=_headers(api_key))
    except httpx.HTTPError as exc:
        raise ValidationError(unreachable(api_url, exc)) from exc
    if r.status_code in (401, 403):
        raise ValidationError(
            "the server rejected the API key (or needs one: was it started with --api-key?)"
        )
    if r.status_code == 404:
        raise ValidationError(
            f"{api_url}/models was not found: is this an OpenAI-compatible server, and is the path right?"
        )
    if r.status_code != 200:
        raise ValidationError(f"the server answered {r.status_code}: {r.text[:200]}")
    try:
        data = r.json().get("data", [])
    except (ValueError, AttributeError):
        raise ValidationError("the server's /models answer isn't the OpenAI format") from None
    out = []
    for m in data if isinstance(data, list) else []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        ctx = m.get("max_model_len") or m.get("context_length") or m.get("context_window")
        out.append(
            {
                "id": str(m["id"]),
                "label": str(m["id"]),
                "context_window": int(ctx) if isinstance(ctx, int | float) and ctx > 0 else None,
                "description": f"served by {m['owned_by']}" if m.get("owned_by") else "",
            }
        )
    return out


async def server_info(http: httpx.AsyncClient, api_url: str, api_key: str | None) -> dict[str, Any]:
    """Which engine this is and its version, from the endpoints each engine has. Best effort:
    nothing here fails a connection test."""
    root = server_root(api_url)
    headers = _headers(api_key)
    info: dict[str, Any] = {"engine": None, "version": None, "healthy": None}

    async def get(path: str) -> httpx.Response | None:
        try:
            r = await http.get(f"{root}{path}", headers=headers, timeout=5)
        except httpx.HTTPError:
            return None
        return r if r.status_code == 200 else None

    def body(r: httpx.Response) -> dict[str, Any]:
        try:
            b = r.json()
        except ValueError:
            return {}
        return b if isinstance(b, dict) else {}

    if r := await get("/health"):
        info["healthy"] = True
    if (r := await get("/api/version")) and "version" in body(r):  # Ollama
        info["engine"], info["version"] = "Ollama", body(r)["version"]
    elif (r := await get("/get_server_info")) and body(r):  # SGLang
        info["engine"], info["version"] = "SGLang", body(r).get("version")
    elif (r := await get("/info")) and "model_id" in body(r):  # TGI
        info["engine"], info["version"] = "TGI", body(r).get("version")
    elif (r := await get("/version")) and "version" in body(r):  # vLLM
        info["engine"], info["version"] = "vLLM", body(r)["version"]
    elif (r := await get("/props")) and body(r):  # llama.cpp server
        info["engine"] = "llama.cpp"
    return info
