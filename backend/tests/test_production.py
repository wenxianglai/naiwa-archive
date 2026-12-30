from fastapi.testclient import TestClient
import pytest
from sqlalchemy import insert, text

from app.main import create_app
from app.models import ArchiveItem
from app.production import configure_edge, create_production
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
            for credential in ("cookie", "authorization"):
                private = client.get(url, headers={**headers, credential: "a=b"})
                assert private.status_code == 200
                assert "x-naiwa-revision" not in private.headers
            assert client.get("/api/v1/me", headers=headers).status_code == 401
            image = url + "/1/image?size=320"
            assert client.get(image).headers["x-naiwa-media"] == f"archive/{'a' * 64}/320.jpg"
            with engine.begin() as db:
                db.execute(text("UPDATE memes SET deleted_at = CURRENT_TIMESTAMP"))
            version[0] = "b" * 32
            assert client.get(url, headers=headers).json()["total"] == 0
            assert client.get(image).status_code == 404
