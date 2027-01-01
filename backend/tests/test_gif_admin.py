"""Administrator-only GIF paths with synthetic originals and an isolated database."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
import sys
from unittest.mock import Mock, patch

from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin import inbox as admin_inbox
from admin.auto_review import AutoReview
from admin.analysis import Analyzer
from admin.light_review import LightReview
from admin.server import create_app
from admin.uploads import archive_upload
from app.models import ArchiveItem
from app.services.accounts import AccountError, encode_user_avatar
from app.services.duplicates import active_images, pictures_in
from scripts import ask_model, crawl_web, restore_images
from tests.gif_samples import gif_bytes
from tests.test_gif_covers import single_frame_apng
from tests.stores import record_scan
from tests.test_ingest import sample
from tests.test_model_review import API, RAW, claim, finish, poll, site, start


def upload(client, raw: bytes, name="a.gif", **params):
    response = client.post("/inbox", params={"name": name, **params}, content=raw, headers=RAW)
    assert response.status_code == 200, response.text
    assert response.json()["digest"] == sha256(raw).hexdigest()
    return response.json()


def test_rejects_ambiguous_or_invalid_uploads_and_keeps_other_entry_points_static(tmp_path):
    raw = gif_bytes()
    with site(tmp_path) as client:
        for endpoint in ("/inbox", "/inspect", "/library/1/image"):
            method = client.put if endpoint.startswith("/library") else client.post
            for name, data, mime in (("a.png", raw, "image/gif"), ("a.gif.jpg", raw, "application/octet-stream"),
                                     ("other.MP4", raw, "application/octet-stream"),
                                     ("a.gif", raw, "image/jpeg"), ("a.gif", sample(), "image/png"),
                                     ("a.png", sample(), "image/gif"), ("a.gif", raw[:-2], "image/gif")):
                response = method(endpoint, params={"name": name}, content=data,
                                  headers={"content-type": mime, "x-previous-digest": "0" * 64})
                assert response.status_code == 422 and "GIF" in response.json()["detail"]
        assert not client.get("/inbox").json()["pictures"]
        assert client.post("/inbox?name=test.png", content=single_frame_apng(), headers=RAW).status_code == 422
        assert client.post("/avatars?name=测试", headers=RAW, content=raw).status_code == 422
        assert client.post("/inbox?name=test.gif", content=raw, headers={"X-Naiwa-Admin": "0"}).status_code == 403
        assert not (tmp_path / "original").exists()
        with pytest.raises(AccountError):
            encode_user_avatar(raw)
        with pytest.raises((OSError, ValueError)):
            crawl_web.validated(raw)


def test_upload_caps_split_signatures_without_reading_another_chunk(monkeypatch):
    monkeypatch.setattr("admin.uploads.GIF_MAX_BYTES", 8)
    chunks = iter([b"G", b"IF89", b"a123"])

    async def receive():
        return {"type": "http.request", "body": next(chunks), "more_body": True}

    request = Request({"type": "http", "headers": [], "query_string": b"name=unknown.img"}, receive)
    with pytest.raises(HTTPException) as failure:
        asyncio.run(archive_upload(request))
    assert failure.value.status_code == 413


def test_mixed_approval_rejection_and_undo(tmp_path):
    raw = gif_bytes()
    jpeg = sample(mode="RGB", codec="JPEG")
    with site(tmp_path) as client:
        inspection = client.post("/inspect?name=a.GIF", headers={"Content-Type": "image/gif"}, content=raw).json()
        assert (inspection["extension"], inspection["frame_count"], inspection["duration_ms"]) == ("gif", 2, 160)
        receipt = upload(client, raw, operation_id="first")
        gif = receipt["digest"]
        assert upload(client, raw, operation_id="first") == receipt
        assert not upload(client, raw, name="another.gif")["added"]
        picture = upload(client, jpeg, name="still.jpg")["digest"]
        other = upload(client, gif_bytes(marker=7))
        assert {p.read_bytes() for p in (tmp_path / "inbox").glob("*.gif")} == {raw, gif_bytes(marker=7)}
        undo = {"digests": [other["digest"]], "undo_tokens": {other["digest"]: other["undo_token"]}}
        assert client.post("/inbox/undo", json=undo).json()["removed"] == [other["digest"]]
        assert client.get("/status").json()["waiting"] == 2
        path = f"/inbox/{gif}"
        entry, still = client.get("/inbox").json()["pictures"]
        assert entry["media_type"] == "gif" and still["media_type"] == "static"
        assert not {"animated", "frame_count", "duration_ms"}.intersection(still)
        assert entry["width"] == entry["height"] == 200
        assert entry["similar"] is entry["model"] is entry["twin"] is None
        thumb = client.get(path + "/image?thumbnail=true")
        assert thumb.headers["content-type"] == "image/png"
        with Image.open(BytesIO(thumb.content)) as cover:
            assert cover.size == (192, 192) and not getattr(cover, "is_animated", False)
            assert cover.getpixel((0, 0)) == (0, 0, 0, 0)
        original = client.get(path + "/image")
        assert original.content == raw and original.headers["content-type"] == "image/gif"
        rejected = client.put(path, json={"reason": "不合适", "waiting_only": True}).json()
        assert rejected["state"] == "rejected" and rejected["media_type"] == "gif"
        assert client.post(path + "/accept", json={}).status_code == 409
        reopened = client.put(path, json={"expected_reason": "不合适", "undo_token": rejected["undo_token"]})
        assert reopened.json()["state"] == "waiting"
        assert client.post(f"/inbox/{picture}/accept", json={}).json()["id"] == 1
        metadata = {"name": "透明动图", "tag": ["测试"], "series": "合集"}
        accepted = client.post(path + "/accept?bulk=true", json=metadata)
        assert accepted.json()["id"] == 2
        assert client.get("/status").json()["waiting"] == 0
        assert upload(client, raw)["meme"] == 2
        assert client.post("/inspect", headers=RAW, content=raw).json()["existing"]["id"] == 2
        row = client.get("/library").json()["items"][0]
        assert all(row[k] == v for k, v in metadata.items())
        assert row["filename"] == "2.gif"
        for size in ("320", "640", "original"):
            response = client.get("/library/2/image", params={"size": size})
            assert response.content == (tmp_path / (f"{size}/2.png" if size != "original" else "original/2.gif")).read_bytes()
            assert response.headers["content-type"] == ("image/gif" if size == "original" else "image/png")
        assert client.get("/library/2/image").content == raw
        for invalid in (raw, single_frame_apng(), sample((200, 201))):
            (tmp_path / "320/2.png").write_bytes(invalid)
            assert client.get("/library/2/image?size=320").status_code == 404
        (tmp_path / "320/2.png").unlink()
        assert client.get("/library/2/image?size=320").status_code == 404


@pytest.mark.parametrize(("frames", "delay"), [(1, 0), (3, 70)])
def test_inbox_reuses_validated_gif_timing_across_upload_scan_and_rejection(tmp_path, frames, delay):
    raw = gif_bytes(frames=frames, delay=delay)
    facts = {"media_type": "gif", "animated": frames > 1, "frame_count": frames, "duration_ms": frames * delay}
    with site(tmp_path) as client, patch.object(admin_inbox, "_PICTURES", {}), \
            patch.object(admin_inbox, "decode_archive", wraps=admin_inbox.decode_archive) as decode:
        receipt = upload(client, raw, operation_id="request")
        assert upload(client, raw, operation_id="request") == receipt
        (tmp_path / "inbox/copy.gif").write_bytes(raw)
        path = f"/inbox/{receipt['digest']}"
        waiting, = client.get("/inbox").json()["pictures"]
        declined = client.put(path, json={"reason": "不合适", "waiting_only": True}).json()
        rejected, = client.get("/inbox").json()["pictures"]
        again = upload(client, raw)
        undo = {"expected_reason": "不合适", "undo_token": declined["undo_token"]}
        reopened = client.put(path, json=undo).json()
        assert waiting["state"] == reopened["state"] == "waiting"
        assert declined["state"] == rejected["state"] == again["state"] == "rejected"
        for entry in (receipt, waiting, declined, rejected, again, reopened):
            assert facts.items() <= entry.items()
        assert decode.call_count == 1


def test_inbox_invalid_gif_cannot_supply_cached_timing_or_authorize_upload(tmp_path):
    raw = gif_bytes()[:-2]
    digest = sha256(raw).hexdigest()
    path = f"/inbox/{digest}"
    with site(tmp_path) as client:
        folder = tmp_path / "inbox"
        folder.mkdir(exist_ok=True)
        (folder / "broken.gif").write_bytes(raw)
        entry, = client.get("/inbox").json()["pictures"]
        assert entry["width"] == 0 and entry["media_type"] == "gif"
        assert not {"animated", "frame_count", "duration_ms"}.intersection(entry)
        assert client.get(path + "/image").status_code == 422
        assert client.post("/inbox?name=other.gif", content=raw, headers=RAW).status_code == 422
        assert client.post(path + "/accept", json={}).status_code == 422
        assert client.put(path, json={"reason": "不合适"}).json()["state"] == "rejected"
        assert not client.get("/library").json()["items"]


def test_two_admins_accept_one_copy(tmp_path):
    raw = gif_bytes()
    with site(tmp_path) as client:
        engine = client.app.state.engine
        gif = upload(client, raw)["digest"]
        path = f"/inbox/{gif}/accept"
        other_app = create_app(tmp_path, inbox=tmp_path / "inbox", engine=engine, cloud=True)
        with TestClient(other_app, base_url="http://localhost", headers={"X-Naiwa-Admin": "1"}) as other:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(admin.post, path, json={}) for admin in (client, other)]
                assert sorted(f.result().status_code for f in futures) == [200, 409]
            assert [row["digest"] for row in client.get("/library").json()["items"]] == [gif]
            assert [p.read_bytes() for p in (tmp_path / "original").iterdir()] == [raw]


def test_failed_gif_publish_stays_pending_and_can_be_retried(tmp_path):
    raw = gif_bytes()
    with site(tmp_path) as client:
        gif = upload(client, raw)["digest"]
        path = f"/inbox/{gif}/accept"
        (tmp_path / "640").touch()
        blocked = client.post(path, json={})
        assert blocked.status_code == 409 and "GIF" in blocked.json()["detail"]
        assert client.get("/inbox").json()["pictures"][0]["state"] == "waiting"
        assert not client.get("/library").json()["items"]
        assert not list((tmp_path / "original").iterdir()) and not list((tmp_path / "320").iterdir())
        (tmp_path / "640").unlink()
        assert client.post(path, json={}).json()["status"] == "imported"


def test_mixed_cloud_job_skips_gif_and_keeps_human_approval(tmp_path):
    with site(tmp_path) as client:
        gif = upload(client, gif_bytes(frames=1), name="no-extension")["digest"]
        png = upload(client, sample(), name="a.png")["digest"]
        assert poll(client).status_code == 204
        assert start(client, gif, gif).json() == {"queued": 0, "skipped": 1}
        assert start(client, gif, png).json() == {"queued": 1, "skipped": 1}
        assert client.get(API).json()["jobs"] == {png: "queued"}
        assert finish(client, png, claim(client, png)).status_code == 204
        assert poll(client).status_code == 204
        assert client.post(f"/inbox/{gif}/accept", json={}).status_code == 200
        assert not client.get(API).json()["jobs"]


def test_model_and_restore_bypass_for_local_gif_and_forged_suffix(tmp_path, monkeypatch):
    raw = gif_bytes()
    inbox = tmp_path / "inbox"
    with site(tmp_path, cloud=False) as client:
        engine = client.app.state.engine
        gif = upload(client, raw)["digest"]
        png = upload(client, sample(), name="still.png")["digest"]
        path = f"/inbox/{gif}"
        record_scan(tmp_path, gif, ["watermark"])
        (inbox / ".model.jsonl").write_text(json.dumps({"digest": gif, "answer": "no", "copy_of": png}))
        entry = client.get("/inbox").json()["pictures"][0]
        assert "restore_issues" not in entry and entry["model"] is entry["twin"] is None
        with patch("admin.restore._command", side_effect=AssertionError), patch("admin.analysis.Analyzer.request",
                                                                            side_effect=AssertionError):
            assert client.post(path + "/analyze").json()["status"] == "unavailable"
            assert client.post(path + "/restore").status_code == 422
            assert client.post(path + f"/accept?restored={png}", json={}).status_code == 422
            assert client.post("/inbox/restore-jobs", json={"digests": [gif]}).status_code == 422
            with patch("admin.restore.Jobs.start", return_value={"total": 1}) as begin:
                assert client.post("/inbox/restore-jobs", json={"digests": [gif, png]}).status_code == 200
                begin.assert_called_once_with({png: inbox / "still.png"})
            forged = inbox / "forged.jpg"
            forged.write_bytes(gif_bytes(marker=9))
            assert ask_model.pictures_in(inbox) == {png: [inbox / "still.png"]}
            assert list(crawl_web.library(tmp_path, inbox)[0]) == [png]
            assert list(LightReview(tmp_path, inbox, tmp_path, engine)._pending()) == [png]
            model = Mock()
            model.request.return_value = {"status": "unavailable"}
            worker = AutoReview(tmp_path, inbox, engine, model)
            worker.marker.parent.mkdir(exist_ok=True)
            (worker.marker.parent / "naiwa-vision.json").touch()
            analyzer = Analyzer(tmp_path, inbox)
            vision = Mock()
            analyzer.vision = vision
            analyzer._check_crawler({"answer": "no", "digest": png}, forged)
            vision.assert_not_called()
            worker.marker.touch()
            worker.model.write_text("{}")
            worker._poll()
            model.request.assert_called_once_with(png, inbox / "still.png", background=True)
            assert client.post(path + "/accept?bulk=true", json={}).status_code == 200
            assert client.post(f"/library/1/restore?digest={gif}").status_code == 422
            assert client.post(f"/inbox/{png}/accept", json={}).status_code == 200
            with Session(engine) as db:
                assert active_images(db) == [(2, png)]
                assert db.scalars(select(ArchiveItem).where(ArchiveItem.extension == "gif")).one().sha256 == gif
            assert [picture.id for picture in pictures_in(engine, tmp_path)] == [2]
        with patch.object(restore_images, "load", side_effect=AssertionError):
            for source in (forged, inbox / "a.gif"):
                monkeypatch.setattr(sys, "argv", ["restore_images", "--source", str(source),
                                                   "--out", str(tmp_path / "results")])
                assert restore_images.main() == 0
