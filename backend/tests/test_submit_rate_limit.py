import asyncio
import os
from uuid import uuid4

import pytest
from conftest import login
from fastapi import Request
from redis.asyncio import Redis

from tools.submit_rate_limit import RateLimitUnavailable, SubmitRateLimiter


@pytest.mark.parametrize("retry_after, expected", [(7, 429), (None, 503)])
def test_submit_limiter_rejects_before_body(setup_app, monkeypatch, retry_after, expected):
    app, client, _ = setup_app
    user_id = login(app, client).json()["id"]
    chat_id = client.post("/api/conversations", json={}).json()["id"]

    class Limiter:
        async def retry_after(self, subject):
            assert subject == user_id
            if retry_after is None:
                raise RateLimitUnavailable
            return retry_after

    def unexpected_body_read(_request):
        pytest.fail("Rejected submissions must not read the request body")

    monkeypatch.setattr(app.state, "submit_rate_limiter", Limiter())
    monkeypatch.setattr(Request, "stream", unexpected_body_read)
    url = f"/api/conversations/{chat_id}/messages"
    response = client.post(url, content=b"upload")
    assert response.status_code == expected
    if retry_after is not None:
        assert response.headers["Retry-After"] == str(retry_after)
    assert client.get(url).json()["messages"] == []


def test_shared_redis_limit_and_expiration():
    url = os.environ.get("TEST_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_REDIS_URL to run against a Redis server")

    async def check():
        async with Redis.from_url(url) as redis:
            first = SubmitRateLimiter(url, 5, 30)
            second = SubmitRateLimiter(url, 5, 30)
            user_id = str(uuid4())
            other_id = str(uuid4())
            key = f"binagent:rate:submit:{user_id}"
            other_key = f"binagent:rate:submit:{other_id}"
            try:
                results = await asyncio.gather(
                    *((first, second)[i % 2].retry_after(user_id) for i in range(20))
                )
                assert results.count(None) == 5
                assert all(0 < wait <= 30 for wait in results if wait is not None)
                assert await redis.type(key) == b"string"
                assert await redis.get(key) == b"5"
                assert await second.retry_after(other_id) is None

                await redis.pexpire(key, 10)
                await asyncio.sleep(0.02)
                assert await first.retry_after(user_id) is None
                assert await redis.get(key) == b"1"
                assert 0 < await redis.pttl(key) <= 30_000
            finally:
                await first.aclose()
                await second.aclose()
                await redis.delete(key, other_key)

    asyncio.run(check())
