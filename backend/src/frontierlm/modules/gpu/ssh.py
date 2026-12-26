"""SSH to GPU machines: pinned host keys, stored key or password only."""

from __future__ import annotations

import asyncio
import shlex
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import asyncssh

from frontierlm.core.errors import ValidationError
from frontierlm.modules.gpu.config import SshSettings
from frontierlm.modules.gpu.parsers import Output


@dataclass(frozen=True)
class HostKey:
    public_key: str
    fingerprint: str
    algorithm: str


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    username: str
    host_key: str
    private_key: str | None = None
    password: str | None = None


def normalize_private_key(text: str, passphrase: str | None = None) -> tuple[str, str]:
    """Validates a pasted key; returns it unencrypted (we encrypt it at rest) and its fingerprint."""
    try:
        key = asyncssh.import_private_key(text.strip() + "\n", passphrase or None)
    except asyncssh.KeyEncryptionError as exc:
        raise ValidationError("the key's passphrase is wrong or missing") from exc
    except asyncssh.KeyImportError as exc:
        if "passphrase" in str(exc).lower():
            raise ValidationError("the key is encrypted: enter its passphrase") from exc
        raise ValidationError("that isn't a private key FrontierLM can read (OpenSSH or PEM)") from exc
    return key.export_private_key("openssh").decode(), key.get_fingerprint("sha256")


def explain(exc: BaseException, host: str) -> str:
    if isinstance(exc, asyncssh.HostKeyNotVerifiable):
        return f"{host}'s host key doesn't match the one you confirmed: it was rebuilt, or isn't that machine"
    if isinstance(exc, asyncssh.ConnectionLost):
        return f"{host} closed the connection: is SSH running on that port?"
    if isinstance(exc, asyncssh.PermissionDenied):
        return "the machine refused the login: check the username and key or password"
    if isinstance(exc, asyncio.TimeoutError | TimeoutError):
        return f"{host} didn't answer in time: check the address, port and firewall"
    if isinstance(exc, socket.gaierror):
        return f"couldn't find {host}: check the address"
    if isinstance(exc, ConnectionRefusedError):
        return f"{host} refused the connection: is SSH running on that port?"
    if isinstance(exc, OSError):
        return f"couldn't reach {host}: {exc.strerror or exc.__class__.__name__}"
    if isinstance(exc, asyncssh.Error):
        return f"SSH error: {exc.reason}"
    return f"SSH error: {exc.__class__.__name__}"


async def fetch_host_key(host: str, port: int, settings: SshSettings) -> HostKey:
    try:
        key = await asyncio.wait_for(
            asyncssh.get_server_host_key(host, port, config=None), settings.connect_timeout_seconds
        )
    except (OSError, asyncssh.Error, TimeoutError) as exc:
        raise ValidationError(explain(exc, host)) from exc
    if key is None:
        raise ValidationError(f"{host} didn't present a host key")
    return HostKey(
        key.export_public_key("openssh").decode().strip(), key.get_fingerprint("sha256"), key.get_algorithm()
    )


@asynccontextmanager
async def connect(target: Target, settings: SshSettings) -> AsyncIterator[asyncssh.SSHClientConnection]:
    try:
        pinned = asyncssh.import_public_key(target.host_key)
        keys = [asyncssh.import_private_key(target.private_key)] if target.private_key else []
        conn = await asyncio.wait_for(
            asyncssh.connect(
                target.host,
                target.port,
                username=target.username,
                known_hosts=([pinned], [], []),
                client_keys=keys,
                password=target.password,
                agent_path=None,
                config=None,
                preferred_auth="publickey" if keys else "password,keyboard-interactive",
                keepalive_interval=settings.keepalive_seconds or None,
                connect_timeout=settings.connect_timeout_seconds,
            ),
            settings.connect_timeout_seconds + 5,
        )
    except (OSError, asyncssh.Error, TimeoutError, ValueError) as exc:
        raise ValidationError(explain(exc, target.host)) from exc
    try:
        yield conn
    finally:
        conn.close()
        await conn.wait_closed()


async def run(conn: asyncssh.SSHClientConnection, command: str, timeout: float) -> Output:  # noqa: ASYNC109
    try:
        r = await conn.run(command, check=False, timeout=timeout)
    except asyncssh.TimeoutError:
        return Output(error=f"timed out after {timeout:.0f}s", exit_status=None)
    except (asyncssh.Error, OSError) as exc:
        return Output(error=explain(exc, "the machine"), exit_status=None)
    return Output(str(r.stdout or ""), str(r.stderr or ""), r.exit_status)


PGID_MARKER = "@@pgid "


def job_command(script: str) -> str:
    """Runs a script in its own process group (printed first) so it can be cancelled."""
    inner = 'echo "' + PGID_MARKER + '$$"; exec sh -lc "$1"'
    q = shlex.quote
    body = (
        "export LC_ALL=C; if command -v setsid >/dev/null 2>&1; "
        f"then exec setsid -w sh -c {q(inner)} job {q(script)}; "
        f"else exec sh -c {q(inner)} job {q(script)}; fi"
    )
    return "sh -c " + q(body)


def kill_command(pgid: int) -> str:
    return f"kill -TERM -{int(pgid)} 2>/dev/null || kill -TERM {int(pgid)}"  # dash rejects `kill --`


async def stream(
    conn: asyncssh.SSHClientConnection,
    command: str,
    on_output: Callable[[str], Awaitable[None]],
    timeout: float,  # noqa: ASYNC109
    stdin: str | None = None,
) -> int | None:
    """Runs a command, passing output (stdout and stderr together) as it arrives; returns the exit status."""
    proc = await conn.create_process(command, stderr=asyncssh.STDOUT)
    if stdin is not None:  # secrets go in here, never on the command line
        proc.stdin.write(stdin)
    proc.stdin.write_eof()

    async def pump() -> None:
        while chunk := await proc.stdout.read(4096):
            await on_output(str(chunk))
        await proc.wait()

    try:
        await asyncio.wait_for(pump(), timeout)
    finally:
        proc.close()
    return proc.exit_status
