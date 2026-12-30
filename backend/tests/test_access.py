"""只在测试内使用临时签名密钥，不连接真实身份提供方。"""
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


@pytest.mark.parametrize("emails", ["", "owner@example.com,", "owner@example.com,*@example.edu", "@example.edu"])
def test_invalid_admin_emails(emails):
    with pytest.raises(ValueError):
        Access(FastAPI(), "example", "a" * 64, emails)
