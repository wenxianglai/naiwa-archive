"""Run from backend/ with python -m scripts.export_contract."""
import asyncio
import json
from pathlib import Path
from secrets import token_hex, token_urlsafe

from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.api.browser_security import allowed_origins
from app.mock import add_gif_fixture, configured_account, create_fixture_app
from app.schemas.accounts import Profile, Register

DOCS = Path(__file__).resolve().parents[2] / "docs"


def encode(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


async def artifacts() -> dict[str, bytes]:
    account = configured_account() or Register(
        username=token_hex(6), password=SecretStr(token_urlsafe(10)), avatar_id=1,
    )
    app = create_fixture_app(account)
    app.state.allow_custom_avatar = False
    files = {"openapi.json": encode(app.openapi())}
    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="https://localhost/api/v1/",
        headers={"Origin": min(allowed_origins())},
    ) as api:
        async def sample(name, path, method="GET", status=200):
            response = await api.request(method, path)
            assert response.status_code == status, response.text
            files[f"mock/{name}.json"] = encode(response.json())
            return response.json()

        first = await sample("page-1", "memes")
        await sample("page-2", "memes?cursor=" + first["next_cursor"])
        await sample("explore-neighbors", "explore-neighbors")
        all_items = await sample("all", "memes?limit=50")
        await sample("filtered", "memes?tag=经典&tag=艺术")
        await sample("ranking", "memes?sort=likes&limit=5")
        await sample("empty", "memes?q=9999")
        await sample("tags", "tags")
        await sample("series", "series")
        await sample("categories", "categories")
        await sample("detail", "memes/1")
        await sample("related", "memes/1/related?limit=6")
        await sample("not-found", "memes/9999", status=404)
        await sample("invalid", "memes?limit=51", status=422)
        await sample("bad-cursor", "memes?cursor=expired", status=422)
        await sample("avatars", "avatars")
        await sample("unauthorized", "me/likes", status=401)
        login = await api.post("auth/login", json={
            "user_id": 1, "password": account.password.get_secret_value(),
        })
        login.raise_for_status()
        # Never export the local username, derived display name or login response.
        me = await api.get("me")
        me.raise_for_status()
        profile = me.json()["data"]
        public_profile = Profile(id=profile["id"], username=f"示例用户{profile['id']}",
                                 avatar_id=profile["avatar_id"])
        files["mock/me.json"] = encode({"data": public_profile.model_dump()})
        await sample("like", "memes/1/like", "PUT")
        await sample("liked-detail", "memes/1")
        await sample("liked", "me/likes")
        await sample("unlike", "memes/1/like", "DELETE")
        for item in all_items["data"]:
            image = await api.get(f"memes/{item['id']}/image")
            image.raise_for_status()
            ext = {"image/jpeg": "jpg", "image/png": "png"}[image.headers["content-type"]]
            files[f"mock/images/{item['id']}.{ext}"] = image.content
        add_gif_fixture(app)
        await sample("gif", "memes?media_type=gif")
        api.headers["X-Naiwa-Media-Revision"] = "1"
        # The synthetic GIF has stable bytes. The PNG encoder can vary across platforms.
        await sample("media-revision", "memes?media_type=gif")
    return files


if __name__ == "__main__":
    for filename, body in asyncio.run(artifacts()).items():
        target = DOCS / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
