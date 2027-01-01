"""只在测试内使用临时签名密钥，不连接真实身份提供方。"""
import os
from time import time
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
import pytest

from admin.access import Access, ORIGIN


def test_admin_access():
    jwt = pytest.importorskip("jwt")
    rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    site = FastAPI()

    @site.api_route("/", methods=["GET", "POST"])
    def index(request: Request):
        return [request.headers["host"], request.headers["origin"], request.headers.get("cookie"),
                request.headers.get("cf-access-jwt-assertion"), request.headers.get("x-naiwa-admin")]

    owner = "owner@example.com"
    portal = Access(site, "example", "a" * 64, owner + ", Editor@example.edu")
    portal.keys.get_signing_key_from_jwt = Mock(return_value=SimpleNamespace(key=key.public_key()))
    client = TestClient(portal, base_url=ORIGIN)
    claims = dict(iss=portal.issuer, aud=[portal.audience], email=owner, exp=int(time()) + 60, sub="owner")

    def login(**changes):
        return {"Cf-Access-Jwt-Assertion": jwt.encode({**claims, **changes}, key, algorithm="RS256")}

    assert client.get("/", headers={"Cf-Access-Authenticated-User-Email": owner}).status_code == 403
    assert client.get("/", headers=login(email="editor@example.edu", sub="editor")).status_code == 200
    assert client.get("/", headers=login(email="other@example.edu")).status_code == 403
    for change in ({"aud": "wrong"}, {"iss": "wrong"}, {"exp": 1}, {"email": "someone@example.com"}):
        assert client.get("/", headers=login(**change)).status_code == 403
    assert client.get("/", headers={**login(), "Host": "localhost"}).status_code == 403
    assert client.get("/", headers=login()).status_code == 200
    assert client.post("/", headers=login()).status_code == 403
    assert client.post("/", headers={**login(), "Origin": "https://other.example.com"}).status_code == 403
    response = client.post("/", headers={**login(), "Origin": ORIGIN, "Cookie": "test=value", "X-Naiwa-Admin": "1"})
    assert response.json() == ["127.0.0.1", "http://127.0.0.1", None, None, "1"]


def test_model_permissions_come_only_from_verified_identity_and_device(monkeypatch):
    pytest.importorskip("jwt")
    site = FastAPI()

    @site.get("/")
    def inspect(request: Request):
        hidden = ("x-naiwa-model-key", "cf-access-token", "cf-access-authenticated-user-email")
        assert all(k not in request.headers for k in hidden)
        return [request.state.model_operator, request.state.model_worker]

    operator = "worker@example.org"
    key = "b" * 64

    def roles(identity, *keys, configured=operator, secret=key):
        portal = Access(site, "example", "a" * 64, operator + ",viewer@example.org",
                        model_operator=configured, worker_key=secret)
        monkeypatch.setattr(portal.keys, "get_signing_key_from_jwt", lambda _: SimpleNamespace(key=None))
        monkeypatch.setattr(portal.jwt, "decode", lambda *_args, **_kwargs: {"email": identity})
        with TestClient(portal, base_url=ORIGIN) as client:
            response = client.get("/", headers=[
                ("Cf-Access-Jwt-Assertion", "synthetic"), ("Cf-Access-Token", "synthetic"),
                ("Cf-Access-Authenticated-User-Email", operator), ("X-Naiwa-Model-Operator", "1"),
                *(("X-Naiwa-Model-Key", value) for value in keys),
            ])
            assert response.status_code == 200
            return response.json()

    assert roles("viewer@example.org", key) == [False, False]
    assert roles(operator, key, configured="other@example.org") == [False, False]
    assert roles(operator, key, secret="") == [False, False]
    assert roles(operator, "short", secret="short") == [False, False]
    assert roles(operator) == roles(operator, "c" * 64) == roles(operator, key, key) == [True, False]
    assert roles(operator.upper(), key) == [True, True]


def test_portal_does_not_pass_device_key_to_subprocesses(tmp_path, monkeypatch):
    from admin import access

    pytest.importorskip("jwt")
    url = SimpleNamespace(username="naiwa_admin.test", query={"sslmode": "verify-full"})
    monkeypatch.setattr(access, "database", lambda: SimpleNamespace(url=url))
    monkeypatch.setattr(access, "storage_root", lambda: tmp_path)
    monkeypatch.setattr(access, "create_app", lambda *args, **kwargs: FastAPI())
    monkeypatch.setenv("NAIWA_PRODUCTION", "1")
    monkeypatch.setenv("NAIWA_ACCESS_TEAM", "example")
    monkeypatch.setenv("NAIWA_ACCESS_AUD", "a" * 64)
    monkeypatch.setenv("NAIWA_ACCESS_EMAIL", "worker@example.org")
    monkeypatch.setenv("NAIWA_MODEL_OPERATOR_EMAIL", "worker@example.org")
    monkeypatch.setenv("NAIWA_MODEL_WORKER_KEY", "b" * 64)
    portal = access.create_portal()
    assert isinstance(portal, Access) and portal.worker_key == "b" * 64
    assert "NAIWA_MODEL_WORKER_KEY" not in os.environ


def test_cloud_model_review_requires_both_access_and_device(tmp_path, monkeypatch):
    from admin.server import create_app
    from tests.stores import store
    from tests.test_ingest import sample

    jwt = pytest.importorskip("jwt")
    rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    operator = "worker@example.org"
    viewer = "reviewer@example.org"
    device_key = "c" * 64
    monkeypatch.setattr("admin.auto_review.AutoReview.start", lambda *_: pytest.fail("cloud ran local models"))
    with store(tmp_path) as engine:
        app = create_app(tmp_path, engine=engine, inbox=tmp_path / "inbox", cloud=True)
        portal = Access(app, "example", "a" * 64, operator + "," + viewer,
                        model_operator=operator, worker_key=device_key)
        portal.keys.get_signing_key_from_jwt = Mock(return_value=SimpleNamespace(key=signer.public_key()))

        def login(email):
            claims = dict(iss=portal.issuer, aud=[portal.audience], email=email, exp=int(time()) + 60, sub=email)
            return {"Cf-Access-Jwt-Assertion": jwt.encode(claims, signer, algorithm="RS256")}

        editor, runner = login(viewer), login(operator)
        worker = {**runner, "X-Naiwa-Model-Key": device_key}
        spoof = {**worker, **editor, "Cf-Access-Authenticated-User-Email": operator}
        with TestClient(portal, base_url=ORIGIN, headers={"X-Naiwa-Admin": "1", "Origin": ORIGIN}) as client:
            raw = sample()
            upload = {**editor, "Content-Type": "application/octet-stream"}
            digest = client.post("/inbox?name=test.png", content=raw, headers=upload).json()["digest"]
            old = {**upload, "X-Digest": digest, "X-Metadata": "{}"}
            assert client.post("/import", content=raw, headers=old).status_code == 409
            assert client.post(f"/inbox/{digest}/analyze", headers=worker).status_code == 403
            assert client.post("/model-review/claim", headers=spoof).status_code == 403
            assert client.post("/model-review/claim", headers=runner).status_code == 403
            assert client.post("/model-review/claim", headers=worker).status_code == 204
            start = {"digests": [digest]}
            assert client.post("/model-review/start", headers=spoof, json=start).status_code == 403
            assert client.post("/model-review/start", headers=runner, json=start).json() == {"queued": 1}
            job = client.post("/model-review/claim", headers=worker)
            assert job.content == raw and job.headers["X-Naiwa-Digest"] == digest
            suggestion = dict(answer="no", tag=["艺术"], series="草图", name=None, version="d" * 12)
            result = dict(digest=digest, lease=job.headers["X-Naiwa-Lease"], suggestion=suggestion)
            assert client.post("/model-review/result", headers=runner, json=result).status_code == 403
            assert client.post("/model-review/result", headers=spoof, json=result).status_code == 403
            assert client.post("/model-review/result", headers=worker, json=result).status_code == 204
            assert client.get("/model-review", headers=editor).json() == {
                "operator": False, "connected": True, "jobs": {}, "results": {digest: suggestion},
                "inbox_revision": client.get("/inbox", headers=editor).json()["inbox_revision"],
            }
            picture, = client.get("/inbox", headers=editor).json()["pictures"]
            assert picture["state"] == "waiting" and picture["suggestion"] == suggestion
            assert not client.get("/library", headers=editor).json()["items"]
            human: dict[str, object] = {"name": "我的选择", "series": None, "tag": []}
            assert client.post(f"/inbox/{digest}/accept", headers=editor, json=human).status_code == 200
            published, = client.get("/library", headers=editor).json()["items"]
            assert {k: published[k] for k in human} == human


@pytest.mark.parametrize("emails", ["", "owner@example.com,", "owner@example.com,*@example.edu", "@example.edu"])
def test_invalid_admin_emails(emails):
    with pytest.raises(ValueError):
        Access(FastAPI(), "example", "a" * 64, emails)
