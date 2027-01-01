"""Public revision checks must never replace a session's personalized search."""
import asyncio
import json
from secrets import token_urlsafe
from unittest.mock import Mock

from tests.cloud_support.gallery import (
    _APP_KEYS, create_app, gallery as gallery, local_postgres as local_postgres, project as project,
)
from app import production
from tests.auth_helpers import signup
from tests.test_live_api import client

ORIGIN = "https://localhost"


def check_event(capsys, method, route, status=200):
    lines = capsys.readouterr().out.splitlines()
    count = len(lines)
    assert count == 1
    try:
        event = json.loads(lines[0])
    except ValueError:
        raise AssertionError("expected a JSON edge event") from None
    elapsed = event.pop("ms", None) if isinstance(event, dict) else None
    # Match the complete event without printing unexpected fields on failure.
    safe = type(elapsed) is int and elapsed >= 0 and event == {
        "event": "http", "method": method, "route": route, "status": status,
    }
    assert safe, "unexpected fields or values in the edge HTTP event"


async def exercise(root, engine, revision, capsys):
    app = create_app(root, engine=engine)
    key = token_urlsafe(32)
    production.configure_edge(app, key)

    def browser(cookies=None):
        api = client(app, cookies)
        api.headers.update({"Origin": ORIGIN, "X-Naiwa-Origin": key,
                            "X-Naiwa-IP": "127.0.0.1", "X-Naiwa-Verified": "1"})
        return api

    async with app.router.lifespan_context(app), browser() as guest, browser() as a, browser() as b:
        capsys.readouterr()
        for member, item in ((a, 1), (b, 2)):
            await signup(member)
            check_event(capsys, "POST", "/api/v1/auth/register")
            assert (await member.put(f"memes/{item}/like")).status_code == 200
            check_event(capsys, "PUT", "/api/v1/memes/{id}/like")

        query = {"q": "晚安"}
        headers = {"X-Naiwa-Public": "1"}
        public = await guest.get("memes", params=query, headers=headers)
        check_event(capsys, "GET", "/api/v1/memes")
        assert public.status_code == 200 and public.headers["cache-control"] == "no-cache"
        assert "set-cookie" not in public.headers
        assert public.headers["x-naiwa-revision"] == revision.return_value
        page = public.json()
        assert page["total"] == 2 and page["liked_ids"] == []
        headers["X-Naiwa-Revision"] = public.headers["x-naiwa-revision"]
        unchanged = await guest.get("memes", params=query, headers=headers)
        assert unchanged.status_code == 304 and not unchanged.content
        check_event(capsys, "GET", None, 304)  # Revalidation returns before routing.
        assert revision.call_count == 2
        revision.reset_mock()

        async def private(api, path, status=200):
            response = await api.get(path, params=query if path == "memes" else None, headers=headers)
            assert revision.call_count == 0, "private reads must skip the public revision lookup"
            assert response.status_code == status
            assert response.headers["cache-control"] == "private, no-store"
            assert "x-naiwa-revision" not in response.headers and "set-cookie" not in response.headers
            check_event(capsys, "GET", f"/api/v1/{path}", status)
            return response.json()

        async def check_search(api, liked):
            matches = await private(api, "memes") == {**page, "liked_ids": liked}
            assert matches, "only the current viewer's liked_ids should differ from the public page"

        async def check_member(api, item):
            await check_search(api, [item])
            body = await private(api, "me/likes")
            assert [row["id"] for row in body["data"]] == body["liked_ids"] == [item]
            assert body["total"] == 1 and body["next_cursor"] is None

        await check_member(a, 1)
        await check_member(b, 2)

        # Revoke A through a copy so A still sends the original Cookie.
        async with browser(a.cookies) as revoker:
            assert (await revoker.post("auth/logout")).status_code == 200
            check_event(capsys, "POST", "/api/v1/auth/logout")
        await check_search(a, [])
        for viewer in (a, guest):
            assert (await private(viewer, "me/likes", 401))["error"]["code"] == "AUTH_REQUIRED"
        await check_member(b, 2)


def test_public_revision_skips_personal_and_revoked_sessions(gallery, monkeypatch, capsys):
    for key in (*_APP_KEYS, "NAIWA_REQUIRE_RUNTIME_ROLE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NAIWA_ORIGINS", ORIGIN)
    revision = Mock(return_value="c" * 32)
    monkeypatch.setattr(production, "revision", revision)
    with gallery(seed=17, size=2) as (root, engine):
        asyncio.run(asyncio.wait_for(exercise(root, engine, revision, capsys), timeout=45))
