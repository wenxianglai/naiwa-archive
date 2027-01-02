"""Exercise the actual admin routes without contacting a remote service."""
from email.message import Message
import json
import stat
from unittest.mock import MagicMock, Mock, patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import SQLAlchemyError

from admin.health import admin_commit, database_checks
from admin.server import create_app
from tests.stores import store


def response(data, kind="application/json", status=200):
    result = Mock(status=status, headers=Message())
    result.headers["Content-Type"] = kind
    result.headers["Set-Cookie"] = "discard=yes"
    result.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    return result


def listing():
    return response({"data": [{"id": 3742, "name": None, "likes": 0, "tag": [], "series": None,
                               "width": 10, "height": 10, "created_at": "2026-12-30T00:00:00Z"}],
                     "total": 1, "next_cursor": None, "liked_ids": []})


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    monkeypatch.delenv("NAIWA_CHECKS_ENV", raising=False)
    monkeypatch.delenv("NAIWA_PRODUCTION", raising=False)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    with store(tmp_path) as db, patch("admin.checks.HTTPSConnection") as https, \
            patch("admin.checks.HTTPConnection", side_effect=AssertionError("unexpected local request")):
        with TestClient(create_app(tmp_path, engine=db, inbox=inbox, cloud=True),
                        base_url="http://127.0.0.1") as client:
            yield client, https


def test_admin_commit_fallback_and_invalid_markers(monkeypatch):
    with patch("admin.health.RELEASE_COMMIT") as marker:
        marker.lstat.side_effect = FileNotFoundError
        monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA", raising=False)
        assert admin_commit() is None
        monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "bad")
        assert admin_commit() is None
        monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "a" * 40)
        assert admin_commit() == "aaaaaaaa"
        marker.lstat.side_effect = PermissionError
        assert admin_commit() is None
        marker.lstat.side_effect = None
        marker.read_bytes.return_value = b"a" * 40 + b"\n"
        for owner, mode, size in [(1, 0o100444, 41), (0, 0o100644, 41), (0, stat.S_IFLNK, 41), (0, 0o100444, 42)]:
            marker.lstat.return_value = Mock(st_uid=owner, st_mode=mode, st_size=size)
            assert admin_commit() is None
        marker.read_bytes.assert_not_called()
        marker.lstat.return_value = Mock(st_uid=0, st_mode=0o100444, st_size=41)
        assert admin_commit() == "aaaaaaaa"
        monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "b" * 40)
        assert admin_commit() is None
        monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA")
        marker.read_bytes.return_value = b"x" * 40 + b"\n"
        assert admin_commit() is None
        marker.read_bytes.side_effect = PermissionError
        assert admin_commit() is None


def test_health_reports_built_admin_revision_without_platform_sha(cloud, monkeypatch):
    client, https = cloud
    monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA", raising=False)
    https.return_value.getresponse.side_effect = [
        listing(), response(b'<div id="root"></div>', "text/html"), response(b"img", "image/png")]
    with patch("admin.health.RELEASE_COMMIT") as marker:
        marker.lstat.return_value = Mock(st_uid=0, st_mode=0o100444, st_size=41)
        marker.read_bytes.return_value = b"0123456789" * 4 + b"\n"
        assert client.get("/checks/health").json()["commit"] == "01234567"


def test_health_uses_anonymous_https_and_real_sample(cloud):
    client, https = cloud
    conn = https.return_value
    conn.getresponse.side_effect = [listing(), response(b'<div id="root"></div>', "text/html"),
                                    response(b"\x89PNG\r\n\x1a\n", "image/png"), listing()]
    report = client.get("/checks/health", headers={"Cookie": "private=yes"}).json()
    assert report["running"] and not report["writes"]
    assert report["environment"] == "Production"
    assert report["website"] == "https://naiwa-archive.com"
    assert all(item["state"] in ("ok", "slow") for item in report["checks"][:3])
    assert client.get("/checks").json()["running"]
    assert client.get("/status").json()["cloud"] is True
    assert all(call.args[0] == "naiwa-archive.com" for call in https.call_args_list)
    assert [call.args[:2] for call in conn.request.call_args_list] == [
        ("GET", "/api/v1/memes?limit=1"), ("GET", "/"),
        ("GET", "/api/v1/memes/3742/image?size=320"), ("GET", "/api/v1/memes?limit=1")]
    assert not any("Cookie" in str(call) for call in conn.request.call_args_list)


@pytest.mark.parametrize("bulk", [False, True])
def test_cloud_can_publish_without_any_model(tmp_path, monkeypatch, bulk):
    from tests.test_ingest import sample

    monkeypatch.setenv("NAIWA_LIGHT_MODELS", str(tmp_path / "configured"))
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    unexpected = AssertionError("cloud attempted local inference")
    with store(tmp_path) as db, patch("admin.server.AutoReview.start", side_effect=unexpected), \
            patch("admin.restore.preview", side_effect=unexpected), patch("admin.restore.Jobs.start", side_effect=unexpected):
        app = create_app(tmp_path, engine=db, inbox=inbox, cloud=True)
        with TestClient(app, base_url="http://127.0.0.1", headers={"X-Naiwa-Admin": "1"}) as client:
            upload = client.post("/inbox?name=test.png", content=sample(),
                                 headers={"Content-Type": "application/octet-stream"})
            assert upload.json()["state"] == "waiting"
            digest = upload.json()["digest"]
            url = f"/inbox/{digest}"
            queue = client.get("/inbox").json()
            assert not queue.get("light") and not queue["pictures"][0].get("suggestion")
            assert not client.get("/library").json()["items"]
            assert client.post(url + "/analyze").status_code == 403
            assert client.post(url + "/restore").status_code == 403
            assert client.post("/inbox/restore-jobs", json={"digests": [digest]}).status_code == 403
            result = client.post(url + "/accept", params={"bulk": bulk}, json={"name": "人工发布", "tag": []})
            assert result.status_code == 200
            item, = client.get("/library").json()["items"]
            assert item["name"] == "人工发布" and not item["tag"] and not item["series"]
            assert client.post(f"/library/{item['id']}/restore?digest={digest}").status_code == 403


@pytest.mark.parametrize("failure, hint", [
    (TimeoutError(), "超时"), (response({}, status=429), "429"),
    (response(b"<html>", "text/html"), "502"), (response({}, status=302), "302"),
])
def test_failed_api_does_not_hide_other_results(cloud, failure, hint):
    client, https = cloud
    https.return_value.getresponse.side_effect = [failure, response(b'<div id="root">', "text/html")]
    report = client.get("/checks/health").json()
    assert not report["running"]
    api, home, media, db = report["checks"][:4]
    assert api["state"] == "down" and hint in api["detail"]
    assert home["state"] in ("ok", "slow")
    assert media["state"] == "skip" and db["state"] == "ok"
    assert https.call_count == 2


def test_cloud_get_and_no_write_or_origin_override(cloud):
    client, https = cloud
    https.return_value.getresponse.return_value = response({}, status=401)
    paths = ["/me/likes", "/suggestions?q=hao", "/memes?tag=%E8%9B%99&limit=10",
             "/memes/7/people", "/memes/7/comments", "/comments/7/avatar", "/users/1",
             "/users/1/avatar", "/me/submissions", "/me/notifications"]
    for path in paths:
        result = client.get("/checks/call", params={"path": path})
        assert result.status_code == 200 and result.json()["code"] == 401, path
    for path in ["https://other.invalid", "//other.invalid", "/not-a-check", "/memes/../tags",
                 "/me/notifications/read", "/comments/7/vote", "/users/1/edit"]:
        assert client.get("/checks/call", params={"path": path}).status_code == 400
    for url in ["/checks/account?picture=1", "/checks/import"]:
        assert client.post(url, headers={"X-Naiwa-Admin": "1"}).status_code == 403
    assert https.call_count == len(paths)


@pytest.mark.parametrize("path", ["/categories", "/explore-neighbors"])
def test_cloud_gallery_check_reaches_only_the_read_endpoint(cloud, path):
    client, https = cloud
    conn = https.return_value
    conn.getresponse.return_value = response({}, status=429)
    result = client.get("/checks/call", params={"path": path})
    assert result.status_code == 200 and result.json()["code"] == 429
    assert client.get("/checks/call", params={"path": path + "/merge"}).status_code == 400
    conn.request.assert_called_once_with("GET", "/api/v1" + path, None, {})


def test_cloud_rejects_invalid_images_and_oversize_json(cloud):
    client, https = cloud
    https.return_value.getresponse.side_effect = [
        response(b"not an image", "image/png"), response(listing().read() + b" " * 2_000_001),
    ]
    for path in ["/memes/1/image", "/memes"]:
        assert client.get("/checks/call", params={"path": path}).json()["code"] == 502


def test_health_checks_active_light_weights(tmp_path, monkeypatch):
    models = tmp_path / "light"
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", str(models))
    monkeypatch.delenv("NAIWA_CHECKS_ENV", raising=False)
    student = models / "model/student"
    student.mkdir(parents=True)
    (student / "detect.onnx").touch()
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    with store(tmp_path) as db, patch("admin.checks.HTTPConnection") as http, patch("admin.server.LightReview.start"):
        http.return_value.getresponse.side_effect = TimeoutError()
        app = create_app(tmp_path, engine=db, inbox=inbox)
        with TestClient(app, base_url="http://127.0.0.1") as client:
            def model_state():
                report = client.get("/checks/health").json()
                assert report["environment"] == "Local" and not report["writes"]
                return next(item["state"] for item in report["checks"] if item["name"] == "审核模型")

            assert client.get("/inbox").json()["light"] is True
            assert model_state() == "skip"
            (student / "detect.json").write_bytes(b"{}")
            assert model_state() == "ok"


def test_empty_library_and_staging(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_CHECKS_ENV", "staging")
    with store(tmp_path) as db, patch("admin.checks.HTTPSConnection") as https:
        https.return_value.getresponse.side_effect = [
            response({"data": [], "liked_ids": [], "next_cursor": None, "total": 0}),
            response(b'<div id="root"></div>', "text/html")]
        app = create_app(tmp_path, engine=db, inbox=tmp_path / "inbox")
        with TestClient(app, base_url="http://127.0.0.1") as client:
            report = client.get("/checks/health").json()
            assert report["environment"] == "Staging" and not report["writes"]
            assert report["running"] and report["checks"][2]["state"] == "skip"
            assert all(c.args[0] == "staging.naiwa-archive.com" for c in https.call_args_list)


def test_database_failure_redacts_errors_and_queue_delay_is_visible():
    engine = Mock()
    engine.connect.side_effect = SQLAlchemyError("private DSN")
    result = database_checks(engine, True)
    assert result[0].state == "down" and "private" not in result[0].detail
    engine = MagicMock()
    sql = engine.connect.return_value.__enter__.return_value.exec_driver_sql
    sql.return_value.one.return_value = (5, 2)
    pending = database_checks(engine, True)[1]
    assert pending.state == "slow" and "2 项超过" in pending.detail
