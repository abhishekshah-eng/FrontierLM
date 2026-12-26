"""Long remote jobs: streamed log, process group for cancelling, periodic ticks."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import asyncssh

from frontierlm.modules.gpu import ssh

Tick = Callable[["RemoteJob"], Awaitable[bool]]  # returns True when the job should be cancelled


def trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return "… earlier output trimmed …\n" + text[-limit:]


class RemoteJob:
    def __init__(self, conn: asyncssh.SSHClientConnection, log_limit: int, command_timeout: float) -> None:
        self.conn = conn
        self.log_limit = log_limit
        self.command_timeout = command_timeout
        self.log = ""
        self.pgid: int | None = None
        self.cancelled = False
        self._pending: list[str] = []

    def note(self, text: str) -> None:
        self._pending.append(text)

    def drain(self) -> None:
        if not self._pending:
            return
        text = "".join(self._pending)
        self._pending.clear()
        if self.pgid is None and ssh.PGID_MARKER in text:
            line = next(ln for ln in text.splitlines() if ln.startswith(ssh.PGID_MARKER))
            self.pgid = int(line[len(ssh.PGID_MARKER) :].strip() or 0) or None
            text = text.replace(line + "\n", "", 1)
        self.log = trim(self.log + text, self.log_limit)

    async def run(
        self,
        script: str,
        timeout: float,  # noqa: ASYNC109
        tick: Tick,
        every: float,
        stdin: str | None = None,
    ) -> int | None:
        async def on_output(chunk: str) -> None:
            self._pending.append(chunk)

        async def watch() -> None:
            while True:
                await asyncio.sleep(every)
                self.drain()
                if await tick(self) and self.pgid and not self.cancelled:
                    self.cancelled = True
                    await ssh.run(self.conn, ssh.kill_command(self.pgid), self.command_timeout)

        watcher = asyncio.create_task(watch())
        try:
            code = await ssh.stream(self.conn, ssh.job_command(script), on_output, timeout, stdin)
        finally:
            watcher.cancel()
        self.drain()
        return code
