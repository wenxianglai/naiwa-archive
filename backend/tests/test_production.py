import asyncio

from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import event, insert, text
from sqlalchemy.exc import SQLAlchemyError

from app.main import create_app
from app.models import ArchiveItem
from app.production import configure_edge, create_production
from app.services.rate_limits import Limits
from tests.stores import store

ORIGIN = "https://naiwa-archive.com"
KEY = "x" * 48
HEADERS = {"X-Naiwa-Origin": KEY, "X-Naiwa-IP": "192.0.2.1"}


def test_no_insecure_defaults(monkeypatch):
    monkeypatch.delenv("NAIWA_ORIGIN_SECRET", raising=False)
    with pytest.raises(ValueError):
        create_production()


def test_edge_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_ORIGINS", ORIGIN)
    with store(tmp_path) as engine:
        with engine.begin() as db:
            db.execute(insert(ArchiveItem).values(id=1, width=400, height=300, file_size=50,
                                                  sha256="a" * 64, extension="jpg"))
        app = create_app(tmp_path, engine=engine)
        version = ["a" * 32]
        monkeypatch.setattr("app.production.revision", lambda engine: version[0])
        configure_edge(app, KEY)
        with TestClient(app, base_url="http://internal") as client:
            assert client.get("/healthz").status_code == 200
            assert client.get("/readyz").status_code == 200
            assert client.get("/docs").status_code == 403
            url = "/api/v1/memes"
            assert client.get(url).status_code == 403
            assert client.get(url, headers={**HEADERS, "X-Naiwa-IP": "bad"}).status_code == 403
            client.headers.update(HEADERS)
            assert client.get(url).json()["total"] == 1
            assert client.post("/api/v1/auth/register", headers={"origin": ORIGIN}).status_code == 403
            headers = {"X-Naiwa-Public": "1"}
            data = client.get(url, headers=headers)
            assert data.headers["x-naiwa-revision"] == version[0]
            headers["X-Naiwa-Revision"] = version[0]
            assert client.get(url, headers=headers).status_code == 304
            assert client.get("/api/v1/categories", headers=headers).status_code == 304
            for credential in ("cookie", "authorization"):
                private = client.get(url, headers={**headers, credential: "a=b"})
                assert private.status_code == 200
                assert "x-naiwa-revision" not in private.headers
            assert client.get("/api/v1/me", headers=headers).status_code == 401
            image = url + "/1/image?size=320"
            assert client.get(image).headers["x-naiwa-media"] == f"archive/{'a' * 64}/320.jpg"
            monkeypatch.setattr("app.api.routes.ORIGINAL", Limits(1))
            download = client.get(image + "&download=true")
            assert download.headers["content-disposition"] == "attachment"
            assert download.headers["x-naiwa-media"] == f"archive/{'a' * 64}/320.jpg"
            assert client.get(url + "/1/image").status_code == 429
            assert client.get(image).status_code == 200
            assert client.get(image + "&size=640").status_code == 422
            with engine.begin() as db:
                db.execute(text("UPDATE memes SET deleted_at = CURRENT_TIMESTAMP"))
            version[0] = "b" * 32
            assert client.get(url, headers=headers).json()["total"] == 0
            assert client.get(image).status_code == 404


def test_concurrent_previews(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_ORIGINS", ORIGIN)
    with store(tmp_path) as engine:
        with engine.begin() as db:
            for i in range(1, 4):
                db.execute(insert(ArchiveItem).values(id=i, width=400, height=300, file_size=50,
                                                      sha256=str(i) * 64, extension="jpg",
                                                      merged_into_id=1 if i == 3 else None))
        app = create_app(tmp_path, engine=engine)
        configure_edge(app, KEY)
        reads = []
        fail = False

        @event.listens_for(engine, "before_cursor_execute")
        def record(conn, cursor, statement, parameters, context, many):
            if statement.startswith("SELECT") and "FROM memes" in statement:
                reads.append(statement)
                if fail:
                    raise SQLAlchemyError("private-marker")

        async def exercise():
            nonlocal fail
            async with AsyncClient(transport=ASGITransport(app=app), headers=HEADERS,
                                   base_url="http://internal/api/v1/memes/") as client:
                urls = ["1/image?size=320", "1/image?size=640", "2/image?size=320",
                        "3/image?size=320", "4/image?size=320", f"{2**63}/image?size=320"]
                results = await asyncio.gather(*(client.get(url) for url in urls))
                assert [r.status_code for r in results] == [200, 200, 200, 307, 404, 404]
                assert [r.headers["x-naiwa-media"] for r in results[:3]] == [
                    f"archive/{'1' * 64}/320.jpg", f"archive/{'1' * 64}/original.jpg",
                    f"archive/{'2' * 64}/320.jpg"]
                assert all(r.headers["content-disposition"] == "inline" for r in results[:3])
                assert results[3].headers["location"] == "/api/v1/memes/1/image?size=320"
                assert len(reads) == 1

                fail = True
                failed = await asyncio.gather(*(client.get(url) for url in urls[:3]))
                assert all(r.status_code == 500 and "private-marker" not in r.text for r in failed)
                fail = False
                with engine.begin() as db:
                    db.execute(text("UPDATE memes SET deleted_at = CURRENT_TIMESTAMP WHERE id = 2"))
                assert (await client.get(urls[2])).status_code == 404
                assert (await client.get(urls[0])).status_code == 200

        asyncio.run(asyncio.wait_for(exercise(), timeout=10))


def test_cancelled_preview_does_not_cancel_the_batch(tmp_path):
    with store(tmp_path) as engine:
        with engine.begin() as db:
            db.execute(insert(ArchiveItem).values(id=1, width=400, height=300, file_size=50,
                                                  sha256="a" * 64, extension="jpg"))
        app = create_app(tmp_path, engine=engine)

        async def exercise():
            previews = app.state.previews
            cancelled = asyncio.create_task(previews.get(engine, 1))
            kept = asyncio.create_task(previews.get(engine, 1))
            await asyncio.sleep(0)
            cancelled.cancel()
            with pytest.raises(asyncio.CancelledError):
                await cancelled
            assert (await kept).id == 1

        asyncio.run(asyncio.wait_for(exercise(), timeout=5))
