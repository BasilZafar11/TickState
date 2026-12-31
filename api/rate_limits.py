import math
import os
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from api.auth import ApiPrincipal

TAKE_SLOT = """
local count = tonumber(redis.call('GET', KEYS[1]) or '0')
local limit = tonumber(ARGV[1])
local outcome = 'rate_limited_requests'
local allowed = 0
if count < limit then
    count = redis.call('INCR', KEYS[1])
    if count == 1 then
        redis.call('EXPIRE', KEYS[1], ARGV[2])
    end
    outcome = 'admitted_requests'
    allowed = 1
end
if #KEYS == 2 then
    redis.call('HINCRBY', KEYS[2], outcome, 1)
end
return {allowed, count, redis.call('PTTL', KEYS[1])}
"""


@dataclass(frozen=True)
class Quota:
    limit: int
    remaining: int
    reset_after_seconds: int

    def headers(self) -> dict[str, str]:
        return {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(self.remaining),
            "X-RateLimit-Reset-After": str(self.reset_after_seconds),
        }


def account_namespace(account_id: int) -> str:
    return f"fraud:{{account:{account_id}}}"


def quota_snapshot(limit: int, count: int, ttl_ms: int) -> Quota:
    return Quota(limit, max(0, limit - count), max(0, math.ceil(ttl_ms / 1000)))


class RateLimiter:
    def __init__(self, redis: Redis, window_seconds: int, key_limit: int, stream_limit: int):
        if min(window_seconds, key_limit, stream_limit) < 1:
            raise ValueError("Rate limit quotas and window must be positive integers.")
        self.redis = redis
        self.window_seconds = window_seconds
        self.key_limit = key_limit
        self.stream_limit = stream_limit
        self.take_slot = redis.register_script(TAKE_SLOT)

    def acquire(self, principal: ApiPrincipal) -> tuple[bool, Quota]:
        if principal.account_id is None:
            keys = ["fraud:{stream}:quota"]
            limit = self.stream_limit
        else:
            namespace = account_namespace(principal.account_id)
            keys = [f"{namespace}:quota:{principal.key_id}", f"{namespace}:usage"]
            limit = self.key_limit
        allowed, count, ttl_ms = self.take_slot(keys=keys, args=[limit, self.window_seconds])
        return bool(allowed), quota_snapshot(limit, count, ttl_ms)

    def usage(self, account_id: int, key_ids: list[int]) -> tuple[int, int, list[Quota]]:
        namespace = account_namespace(account_id)
        with self.redis.pipeline() as pipe:
            pipe.hmget(f"{namespace}:usage", ["admitted_requests", "rate_limited_requests"])
            for key_id in key_ids:
                key = f"{namespace}:quota:{key_id}"
                pipe.get(key)
                pipe.pttl(key)
            totals, *values = pipe.execute()
        admitted, rate_limited = (int(value or 0) for value in totals)
        quotas = [
            quota_snapshot(self.key_limit, int(count or 0), ttl_ms)
            for count, ttl_ms in zip(values[::2], values[1::2])
        ]
        return admitted, rate_limited, quotas

    def is_available(self) -> bool:
        try:
            return bool(self.redis.ping())
        except RedisError:
            return False

    def close(self) -> None:
        self.redis.close()


def create_rate_limiter() -> RateLimiter:
    client = Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        socket_connect_timeout=1,
        socket_timeout=1,
        retry=Retry(NoBackoff(), 0),
    )
    try:
        return RateLimiter(
            client,
            window_seconds=int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60")),
            key_limit=int(os.getenv("RATE_LIMIT_REQUESTS", "60")),
            stream_limit=int(os.getenv("STREAM_RATE_LIMIT_REQUESTS", "600")),
        )
    except ValueError:
        client.close()
        raise


def get_rate_limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


ScoringLimiter = Annotated[RateLimiter, Depends(get_rate_limiter)]
