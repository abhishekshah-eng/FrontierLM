"""Distributed rate limiting (shared by every worker) using a Redis GCRA limiter.

GCRA (generic cell rate algorithm) is a token bucket that stores a single timestamp, so it is
cheap and atomic in one Lua call. Limits are per deployment (e.g. Gemini free tier: N RPM).
"""

from __future__ import annotations

import asyncio
import random

from redis.asyncio import Redis

from frontierlm.infra.redis import get_redis

# KEYS[1]=key  ARGV: emission_interval_ms, burst, now_ms
# Returns 0 when allowed, otherwise milliseconds to wait.
_GCRA_LUA = """
local key = KEYS[1]
local interval = tonumber(ARGV[1])
local burst = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local tat = tonumber(redis.call('GET', key) or now)
if tat < now then tat = now end
local allow_at = tat - (burst * interval)
if now < allow_at then
  return allow_at - now
end
local new_tat = tat + interval
redis.call('SET', key, new_tat, 'PX', math.ceil(new_tat - now + interval))
return 0
"""


class RateLimiter:
    def __init__(self, redis: Redis | None = None) -> None:
        self.redis = redis or get_redis()
        self._script = self.redis.register_script(_GCRA_LUA)

    async def try_acquire(self, key: str, per_minute: int, burst: int = 1) -> float:
        """Return 0.0 if a slot was taken, else seconds to wait before trying again."""
        interval_ms = 60_000 / max(per_minute, 1)
        secs, micros = await self.redis.time()  # use Redis clock so all workers agree
        now_ms = int(secs) * 1000 + int(micros) // 1000
        wait_ms = await self._script(keys=[f"fl:rl:{key}"], args=[interval_ms, burst - 1, now_ms])
        return float(wait_ms) / 1000.0

    async def acquire(self, key: str, per_minute: int | None, burst: int = 1) -> None:
        if not per_minute:
            return
        while True:
            wait = await self.try_acquire(key, per_minute, burst)
            if wait <= 0:
                return
            await asyncio.sleep(wait + random.uniform(0, 0.05))
