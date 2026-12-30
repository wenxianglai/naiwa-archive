import asyncio
import hashlib
import hmac
import time
from unittest.mock import patch

import httpx
import pytest

from deploy.cloud.admin.avatar_transfer import fetch
from deploy.cloud.api.app.cloud_entry import PREFIX, Avatars


def test_avatar_request(tmp_path, monkeypatch):
    async def denied(scope, receive, send):
        raise AssertionError("unexpected forwarding")

    service = "fixture"
    name = "user_avatars/1-" + "d" * 32 + ".png"
    (tmp_path / "user_avatars").mkdir()
    (tmp_path / name).write_bytes(b"fake test image")
    secret = "a" * 64
    monkeypatch.setenv("AVATAR_BACKUP_KEY", secret)
    monkeypatch.setenv("AVATAR_API_SERVICE", service)
    app = Avatars(denied, tmp_path, secret, service)

    def request(url, *, headers, trust_env, follow_redirects, timeout):
        assert not trust_env and not follow_redirects

        async def get():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
                return await client.get(url, headers=headers)

        return asyncio.run(get())

    with patch.object(httpx, "get", request):
        assert fetch(name) == b"fake test image"
        assert fetch("ready") == b""
        with pytest.raises(httpx.HTTPStatusError):
            fetch("secret")

    async def verify():
        path = PREFIX + name

        def signed(p, off=0):
            stamp = str(int(time.time()) + off)
            signature = hmac.new(secret.encode(), (stamp + "\n" + p).encode(), hashlib.sha256).hexdigest()
            return {"X-Timestamp": stamp, "X-Auth": signature}

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://" + app.host
        ) as c:
            assert (await c.get(path)).status_code == 404
            assert (await c.get(path, headers=signed(path, -100))).status_code == 404
            assert (await c.get(path, headers=signed(path + "1"))).status_code == 404
            assert (
                await c.get(path, headers=signed(path) | {"Host": "public.example.com"})
            ).status_code == 404
            assert (await c.get(path + "?v=1", headers=signed(path))).status_code == 404

    asyncio.run(verify())
