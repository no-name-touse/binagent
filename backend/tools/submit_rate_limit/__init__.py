"""Per-user fixed-window limits for chat submissions."""

import asyncio
import math

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

_CHECK = """
local key = KEYS[1]
local current = tonumber(redis.call('GET', key) or '0')
if current >= tonumber(ARGV[1]) then
    return math.max(1, redis.call('PTTL', key))
end
if current == 0 then
    redis.call('SET', key, 1, 'PX', ARGV[2])
else
    redis.call('INCR', key)
end
return 0
"""


class RateLimitUnavailable(Exception):
    """The submission rate limit could not be checked."""


class SubmitRateLimiter:
    def __init__(self, redis_url: str, limit: int, window_seconds: int):
        # Retrying after a lost reply could count the same request twice.
        self._redis = Redis.from_url(redis_url, retry=Retry(NoBackoff(), 0))
        self._check = self._redis.register_script(_CHECK)
        self._args = (limit, window_seconds * 1000)

    async def retry_after(self, user_id: str) -> int | None:
        try:
            async with asyncio.timeout(0.5):
                wait_ms = await self._check(
                    keys=[f"binagent:rate:submit:{user_id}"], args=self._args
                )
        except (RedisError, TimeoutError) as exc:
            raise RateLimitUnavailable from exc
        return math.ceil(wait_ms / 1000) if wait_ms else None

    async def aclose(self) -> None:
        await self._redis.aclose()
