"""Digest groups must choose a reviewable pending file without losing any copies."""
from hashlib import file_digest, sha256
import os
from pathlib import Path
import json
from unittest.mock import patch

import pytest

from admin import inbox
from admin.light_review import LightReview
from app.services.ingest import Metadata
from scripts.import_images import run
from tests.gif_samples import gif_bytes
from tests.test_gif_admin import upload
from tests.test_ingest import sample
from tests.test_model_review import RAW, claim, finish, poll, site, start


@pytest.fixture(params=["png", "gif"])
def picture(request):
    if request.param == "png":
        return sample(), ".png", ".gif"
    return gif_bytes(), ".gif", ".jpg"


@pytest.mark.parametrize("valid_first", [True, False])
def test_chooses_matching_pending_copy_even_after_previewing_wrong_one(tmp_path, picture, valid_first):
    raw, good, bad = picture
    digest = sha256(raw).hexdigest()
    path = f"/inbox/{digest}"
    folder = tmp_path / "inbox"
    rejected = folder / inbox.REJECTED / inbox.REASONS[0]
    rejected.mkdir(parents=True)
    valid = folder / ("0" if valid_first else "1")
    valid = valid.with_suffix(good)
    wrong = folder / (("1" if valid_first else "0") + bad)
    with site(tmp_path) as client:
        (rejected / ("older" + good)).write_bytes(raw)
        assert client.get(path + "/image").content == raw
        wrong.write_bytes(raw)
        # A cached valid rejected copy must not mask a pending suffix error.
        assert client.get(path + "/image").status_code == 422
        assert client.post(path + "/accept", json={}).status_code == 422
        assert poll(client).status_code == 204
        assert start(client, digest).json() == {"queued": 0, "skipped": 1}

        valid.write_bytes(raw)
        # First access after an external copy, without fetching the list again.
        original = client.get(path + "/image")
        assert original.content == raw and original.headers["content-type"] == f"image/{good[1:]}"
        assert client.get(path + "/image?thumbnail=true").headers["content-type"] == "image/png"
        assert client.put(path, json={}).json()["name"] == valid.name
        row, = client.get("/inbox").json()["pictures"]
        assert row["name"] == valid.name and row["width"] and row["state"] == "waiting"
        assert client.get("/status").json()["waiting"] == 1
        if good == ".gif":
            assert start(client, digest).json() == {"queued": 0, "skipped": 1}
        else:
            assert start(client, digest).json() == {"queued": 1}
            assert finish(client, digest, claim(client, digest)).status_code == 204

        assert client.post(path + "/accept?bulk=true", json={}).json()["status"] == "imported"
        assert client.get("/library/1/image").content == valid.read_bytes() == wrong.read_bytes() == raw
        valid.unlink()
        duplicate = upload(client, raw, "again" + good)
        assert duplicate["state"] == "accepted" and not duplicate["added"]


def test_local_analysis_and_repair_refresh_wrong_copy(tmp_path):
    raw = sample()
    digest = sha256(raw).hexdigest()
    path = f"/inbox/{digest}"
    folder = tmp_path / "inbox"
    folder.mkdir()
    (folder / "0.gif").write_bytes(raw)
    with site(tmp_path, cloud=False) as client:
        assert client.get(path + "/image").status_code == 422
        valid = folder / "1.png"
        valid.write_bytes(raw)
        with patch("admin.analysis.Analyzer.request", return_value={"status": "pending"}) as analyze:
            assert client.post(path + "/analyze").json() == {"status": "pending"}
            analyze.assert_called_once_with(digest, valid)
        with patch("admin.restore.Jobs.start", return_value={"total": 1}) as repair:
            assert client.post("/inbox/restore-jobs", json={"digests": [digest]}).status_code == 200
            repair.assert_called_once_with({digest: valid})
        lighter = LightReview(tmp_path, folder, tmp_path, client.app.state.engine)
        assert lighter._pending()[digest].path == valid


def test_reupload_recovers_only_pending_wrong_suffix_and_undo_keeps_original(tmp_path, picture):
    raw, good, bad = picture
    digest = sha256(raw).hexdigest()
    path = f"/inbox/{digest}"
    folder = tmp_path / "inbox"
    folder.mkdir()
    wrong = folder / ("0" + bad)
    wrong.write_bytes(raw)
    with site(tmp_path) as client:
        assert client.get(path + "/image").status_code == 422
        receipt = upload(client, raw, "1" + good, operation_id="retry")
        assert receipt["added"] and receipt["state"] == "waiting"
        assert upload(client, raw, "1" + good, operation_id="retry") == receipt
        assert not upload(client, raw, "2" + good)["added"]
        assert client.get(path + "/image").content == raw
        undo = {"digests": [digest], "undo_tokens": {digest: receipt["undo_token"]}}
        assert client.post("/inbox/undo", json=undo).json() == {"removed": [digest]}
        assert wrong.read_bytes() == raw and not (folder / ("1" + good)).exists()
        assert client.get(path + "/image").status_code == 422
        rejection = client.put(path, json={"reason": "不合适", "waiting_only": True}).json()
        assert rejection["state"] == "rejected"
        blocked = upload(client, raw, "2" + good)
        assert blocked["state"] == "rejected" and not blocked["added"]
        assert not (folder / ("2" + good)).exists()


def test_batch_import_can_recover_a_pending_group_but_not_rejected(tmp_path, picture, capsys):
    raw, good, bad = picture
    digest = sha256(raw).hexdigest()
    folder, source = tmp_path / "inbox", tmp_path / "source"
    folder.mkdir()
    source.mkdir()
    (folder / ("0" + bad)).write_bytes(raw)
    (source / ("1" + good)).write_bytes(raw)

    with site(tmp_path) as client:
        def batch(dry_run=False):
            assert run(source, tmp_path / "media", Metadata(), None, dry_run,
                       engine=client.app.state.engine, inbox=folder) == 0
            return json.loads(capsys.readouterr().out.splitlines()[0])["status"]

        assert batch(True) == "ready" and batch() == "queued" and batch() == "duplicate"
        assert client.get(f"/inbox/{digest}/image").content == raw
        assert client.put(f"/inbox/{digest}", json={"reason": "带广告"}).json()["state"] == "rejected"
        (folder / inbox.REJECTED / "带广告" / ("1" + good)).unlink()
        assert batch() == "duplicate"


@pytest.fixture(params=[".gif", ".jpg"])
def oversized(tmp_path, request, monkeypatch):
    raw = gif_bytes(marker=23)
    folder = tmp_path / "inbox"
    folder.mkdir()
    path = folder / ("too-large" + request.param)
    path.write_bytes(raw)
    for module in ("admin.uploads", "app.services.gif"):
        monkeypatch.setattr(module + ".GIF_MAX_BYTES", len(raw) - 1)
    return path, raw, sha256(raw).hexdigest()


def test_inbox_streams_oversized_gif_for_rejection_only(tmp_path, oversized, monkeypatch):
    file, raw, digest = oversized
    path = f"/inbox/{digest}"
    read = Path.read_bytes

    def no_buffering(p):
        assert p.name != file.name
        return read(p)

    monkeypatch.setattr(Path, "read_bytes", no_buffering)
    with site(tmp_path) as client, patch("admin.inbox.decode_archive", side_effect=AssertionError), \
            patch("admin.inbox.hashlib.file_digest", wraps=file_digest) as stream_hash:
        row, = client.get("/inbox").json()["pictures"]
        assert row["digest"] == digest and row["state"] == "waiting"
        assert row["width"] == 0 and row["media_type"] == "gif"
        assert client.get("/status").json()["waiting"] == 1
        assert client.get(path + "/image").status_code == 422
        assert client.get(path + "/image?thumbnail=true").status_code == 422
        assert client.post(path + "/accept", json={}).status_code == 422
        assert client.post("/inbox", params={"name": file.name}, content=raw, headers=RAW).status_code == 413
        assert poll(client).status_code == 204
        assert start(client, "0" * 64).status_code == 409
        still = upload(client, sample(), "still.png")["digest"]
        assert start(client, digest, still).json() == {"queued": 1, "skipped": 1}
        assert finish(client, still, claim(client, still)).status_code == 204
        # A second scan reuses the digest. Non-inbox callers keep their strict byte limit.
        stream_hash.assert_called_once()
        with pytest.raises(ValueError):
            list(inbox.file_digests([file]))
        rejected = client.put(path, json={"reason": "带广告", "waiting_only": True}).json()
        assert rejected["state"] == "rejected" and not file.exists()
        assert read(file.parent / inbox.REJECTED / "带广告" / file.name) == raw
        assert client.get("/library").json()["items"] == []


def test_oversized_rejection_rechecks_full_digest_before_moving(tmp_path, oversized):
    file, raw, digest = oversized
    with site(tmp_path) as client:
        row, = client.get("/inbox").json()["pictures"]
        assert row["digest"] == digest
        stamp = file.stat()
        replacement = raw[:-1] + b"X"
        file.write_bytes(replacement)
        os.utime(file, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        assert client.put(f"/inbox/{digest}", json={"reason": "带广告"}).status_code == 409
        assert file.read_bytes() == replacement
        updated, = client.get("/inbox").json()["pictures"]
        assert updated["digest"] == sha256(replacement).hexdigest()
        assert updated["state"] == "waiting"


def test_oversized_hash_failure_stays_retryable(tmp_path, oversized):
    _, _, digest = oversized
    with site(tmp_path) as client:
        assert poll(client).status_code == 204
        with patch("admin.inbox.hashlib.file_digest", side_effect=PermissionError):
            assert start(client, digest).status_code == 503
            assert start(client, "0" * 64).status_code == 503
        assert start(client, "0" * 64).status_code == 409
        assert start(client, digest).json() == {"queued": 0, "skipped": 1}
