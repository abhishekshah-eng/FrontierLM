"""Durable work queues on Redis Streams with consumer groups.

Postgres remains the source of truth for job state; stream messages only carry IDs.
Delivery is at-least-once: consumers must be idempotent (they re-check state in Postgres).
Messages that a crashed consumer never acknowledged are re-claimed via XAUTOCLAIM.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from frontierlm.infra.redis import get_redis

STREAM_PREFIX = "fl:stream:"
CONSUMER_GROUP = "frontierlm"


class Queue(StrEnum):
    CONTROL = "control"  # dataset imports, run planning
    INFERENCE = "inference"  # one message per inference job
    EVALUATION = "evaluation"  # one message per evaluation run
    INGEST = "ingest"  # dataset import inspection + processing (CPU/disk heavy)
    GPU = "gpu"  # SSH work on GPU machines


@dataclass(frozen=True, slots=True)
class Message:
    id: str
    payload: dict[str, Any]
    delivery_count: int = 1


class StreamQueue:
    def __init__(self, queue: Queue, redis: Redis | None = None, maxlen: int = 1_000_000) -> None:
        self.queue = queue
        self.stream = f"{STREAM_PREFIX}{queue.value}"
        self.redis = redis or get_redis()
        self.maxlen = maxlen
        self._group_ready = False

    async def ensure_group(self) -> None:
        if self._group_ready:
            return
        try:
            await self.redis.xgroup_create(self.stream, CONSUMER_GROUP, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        self._group_ready = True

    async def publish(self, payload: dict[str, Any]) -> str:
        await self.ensure_group()
        return await self.redis.xadd(
            self.stream, {"data": json.dumps(payload)}, maxlen=self.maxlen, approximate=True
        )

    async def publish_many(self, payloads: list[dict[str, Any]], chunk: int = 1000) -> int:
        await self.ensure_group()
        for start in range(0, len(payloads), chunk):
            async with self.redis.pipeline(transaction=False) as pipe:
                for p in payloads[start : start + chunk]:
                    pipe.xadd(self.stream, {"data": json.dumps(p)}, maxlen=self.maxlen, approximate=True)
                await pipe.execute()
        return len(payloads)

    async def consume(self, consumer: str, count: int = 10, block_ms: int = 5000) -> list[Message]:
        await self.ensure_group()
        resp = await self.redis.xreadgroup(
            CONSUMER_GROUP, consumer, {self.stream: ">"}, count=count, block=block_ms
        )
        return [m for _, entries in resp or [] for m in self._decode(entries)]

    async def reclaim(self, consumer: str, min_idle_ms: int, count: int = 50) -> list[Message]:
        """Take over messages left pending by consumers that died."""
        await self.ensure_group()
        resp = await self.redis.xautoclaim(
            self.stream, CONSUMER_GROUP, consumer, min_idle_time=min_idle_ms, start_id="0-0", count=count
        )
        entries = resp[1] if resp else []
        return list(self._decode(entries))

    async def ack(self, message_id: str) -> None:
        async with self.redis.pipeline(transaction=False) as pipe:
            pipe.xack(self.stream, CONSUMER_GROUP, message_id)
            pipe.xdel(self.stream, message_id)
            await pipe.execute()

    async def stats(self) -> dict[str, int]:
        await self.ensure_group()
        length = await self.redis.xlen(self.stream)
        pending = await self.redis.xpending(self.stream, CONSUMER_GROUP)
        return {"length": int(length), "pending": int(pending.get("pending", 0) if pending else 0)}

    @staticmethod
    def _decode(entries: list[Any]) -> list[Message]:
        out: list[Message] = []
        for msg_id, fields in entries:
            if not fields:  # deleted entry
                continue
            try:
                payload = json.loads(fields.get("data", "{}"))
            except json.JSONDecodeError:
                payload = {"_invalid": fields}
            out.append(Message(id=msg_id, payload=payload))
        return out


def get_queue(queue: Queue) -> StreamQueue:
    return StreamQueue(queue)
