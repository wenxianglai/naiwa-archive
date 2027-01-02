"""Manual admin edits, mixed-format replacement, merge ownership and undo."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from PIL import Image
from sqlalchemy.orm import Session

from admin.merge_state import reserved_files
from app.models import ArchiveItem, MemeMerge, User, UserLike
from app.services.ingest import Metadata, ingest, lock_writes
from tests.gif_samples import gif_bytes
from tests.test_gif_covers import single_frame_apng
from tests.test_ingest import sample
from tests.test_model_review import RAW, site


def replacement(client, previous: bytes, image: bytes, **params) -> dict:
    headers = {**RAW, "X-Previous-Digest": sha256(previous).hexdigest()}
    response = client.put("/library/1/image", content=image, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def commit(client, url, **options):
    preview = client.post(url + "/preview", json=options)
    assert preview.status_code == 200 and not preview.json()["conflicts"], preview.text
    data = {**options, "revision": preview.json()["revision"], "operation_id": uuid4().hex}
    response = client.post(url, json=data)
    assert response.status_code == 200, response.text
    assert client.post(url, json=data).json() == response.json()
    return response.json()


def test_edit_visibility_and_replace_both_directions(tmp_path):
    raw = gif_bytes()
    first = sample(mode="RGB", codec="JPEG")
    with site(tmp_path) as client:
        engine = client.app.state.engine
        assert ingest(first, Metadata(), tmp_path, engine).id == 1
        gif = replacement(client, first, raw, name="test.gif")
        assert gif["filename"].endswith(".gif") and gif["digest"] == sha256(raw).hexdigest()
        assert (gif["media_type"], gif["animated"], gif["frame_count"], gif["duration_ms"]) == ("gif", True, 2, 160)
        assert (tmp_path / "original/1.jpg").read_bytes() == first
        with Session(engine) as db:
            item = db.get_one(ArchiveItem, 1)
            assert item.animated and item.frame_count == 2 and item.duration_ms == 160
            version = item.media_version
            assert version and version in gif["filename"]
            for size in ("320", "640"):
                with Image.open(tmp_path / item.media_key(size)) as cover:
                    assert cover.format == "PNG" and cover.size == (200, 200)
                    assert not getattr(cover, "is_animated", False)
        labels = {"name": "改名", "tag": ["新标签"], "series": "新合集"}
        edit = {"digest": gif["digest"], "previous": {}, "metadata": labels}
        result = client.put("/library/1", json=edit)
        assert result.status_code == 200 and all(result.json()[k] == v for k, v in labels.items())
        assert client.get("/overview").json()["changes"][0]["media_type"] == "gif"
        assert client.post("/vocabulary", json={"kind": "tag", "action": "create", "name": "另一个"}).status_code == 200
        move = {"kind": "tag", "source": "新标签", "target": "另一个"}
        assert client.post("/vocabulary/merge/preview", json=move).json()["items"][0]["media_type"] == "gif"
        with Session(engine) as db, db.begin():
            user = User(username="测试", login_name="test", password_hash="unused", recovery_code_hash="unused")
            db.add(user)
            db.flush()
            db.add(UserLike(user_id=user.id, meme_id=1))
            db.get_one(ArchiveItem, 1).likes = 1
        assert client.get("/users/1/likes").json() == [1]
        assert client.get("/users/1/likes?include_media=true").json() == [{"id": 1, "media_type": "gif"}]
        rows = [{"id": 1, "digest": gif["digest"], "previous": labels}]
        for action in ("trash", "restore"):
            response = client.post("/batch", json={"action": action, "rows": rows})
            assert response.status_code == 200, response.text
            library = client.get("/library").json()
            target = library["trash" if action == "trash" else "items"]
            assert len(target) == 1 and target[0]["likes"] == 1
            assert client.get("/users/1/likes").json() == ([] if action == "trash" else [1])
        assert client.get("/library/1/image").content == raw
        png = sample(size=(40, 22))
        headers = {**RAW, "X-Previous-Digest": gif["digest"]}
        assert client.put("/library/1/image", headers=headers, content=png,
                          params={"restored": sha256(png).hexdigest()}).status_code == 422
        static = replacement(client, raw, png)
        assert all(static[k] == v for k, v in labels.items())
        with Session(engine) as db:
            item = db.get_one(ArchiveItem, 1)
            assert not item.animated and (item.frame_count, item.duration_ms) == (1, None)
            assert version != item.media_version and item.media_key("320") == item.media_key("original")
        assert (tmp_path / "original" / gif["filename"]).read_bytes() == raw
        assert client.get("/library/1/image?size=320").content == png
        retained = client.post("/inbox?name=again.gif", content=raw, headers=RAW).json()
        assert not retained["added"] and retained["state"] == "accepted"


def test_admin_cover_and_original_reject_the_digest_from_before_replacement(tmp_path):
    jpeg = sample((200, 200), mode="RGB", codec="JPEG")
    gif = gif_bytes()
    with site(tmp_path) as client:
        ingest(jpeg, Metadata(), tmp_path, client.app.state.engine)
        stale = sha256(jpeg).hexdigest()
        url = "/library/1/image"
        assert client.get(url, params={"v": stale}).content == jpeg
        current = replacement(client, jpeg, gif, name="new.gif")["digest"]
        for size in ("320", "640", "original"):
            reply = client.get(url, params={"v": stale, "size": size})
            assert reply.status_code == 409
            assert reply.headers["content-type"] == "application/json"
            result = client.get(url, params={"v": current, "size": size})
            assert result.content == client.get(url, params={"size": size}).content
            assert result.headers["content-type"] == ("image/gif" if size == "original" else "image/png")


def test_batch_undo_checks_explicit_previous_name_under_lock_and_accepts_legacy_rows(tmp_path):
    with site(tmp_path) as client:
        engine = client.app.state.engine
        rows: list[dict] = []
        for image in (sample(), gif_bytes()):
            result = ingest(image, Metadata(), tmp_path, engine)
            rows.append({"id": result.id, "digest": sha256(image).hexdigest(), "previous": {"name": None}})

        def rename_before_lock(db):
            with Session(engine) as other, other.begin():
                lock_writes(other)
                other.get_one(ArchiveItem, 2, with_for_update=True).name = "新名称"
            lock_writes(db)

        batch = {"action": "trash", "rows": rows}
        with patch("admin.manage.lock_writes", rename_before_lock):
            assert client.post("/batch", json=batch).status_code == 409
        rows[1]["previous"] = {"name": "旧名称"}
        assert client.post("/batch", json=batch).status_code == 409
        assert not client.get("/library").json()["trash"]
        rows[1]["previous"] = {}  # Legacy clients send only tag and series.
        assert client.post("/batch", json=batch).json() == {"count": 2}
        rows[1]["previous"] = {"name": "新名称"}
        assert client.post("/batch", json={"action": "restore", "rows": rows}).json() == {"count": 2}
        assert client.get("/library").json()["items"][0]["name"] == "新名称"


def test_merge_borrowed_gif_then_replace_and_undo(tmp_path):
    raw = gif_bytes(frames=3, delay=110)
    first = sample()
    second = gif_bytes(frames=1, marker=7, delay=40)
    with site(tmp_path) as client:
        engine = client.app.state.engine
        for image in (first, raw):
            ingest(image, Metadata(), tmp_path, engine)
        merged = commit(client, "/merges", ids=[1, 2], target_id=1, media_id=2)
        facts = merged["after"]["media"]
        assert (facts["owner"], facts["frame_count"], facts["duration_ms"]) == (2, 3, 330)
        assert client.get("/library/1/image").content == raw
        assert client.get("/library/1/image?size=640").content == (tmp_path / "640/2.png").read_bytes()
        assert client.get("/library/2/image").status_code == 404
        replacement(client, raw, second)
        assert ingest(raw, Metadata(), tmp_path, engine).id == 1
        with Session(engine) as db:
            reserved, = reserved_files(db)
            assert reserved.extension == "gif" and reserved.frame_count == 3 and reserved.duration_ms == 330
            assert reserved.media_key("320") == "320/2.png"
        url = f"/merges/{merged['id']}/undo"
        assert client.post(url + "/preview", json={}).json()["conflicts"] == ["media"]
        cover = tmp_path / "320/2.png"
        saved = cover.read_bytes()
        cover.unlink()
        assert client.post(url + "/preview", json={}).status_code == 409
        cover.write_bytes(saved)
        commit(client, url, resolve={"media": "current"})
        with Session(engine) as db:
            for key, image, frames, duration in ((1, second, 1, 40), (2, raw, 3, 330)):
                row = db.get_one(ArchiveItem, key)
                assert row.media_owner_id is None and row.extension == "gif"
                assert (row.frame_count, row.duration_ms) == (frames, duration)
                assert client.get(f"/library/{key}/image").content == image
                for size in ("320", "640"):
                    with Image.open(BytesIO(client.get(f"/library/{key}/image?size={size}").content)) as png:
                        assert png.format == "PNG" and png.getpixel((67, 67)) == (40, 180, 7 if key == 1 else 0, 255)


def test_undo_keeps_legacy_static_snapshots_readable(tmp_path):
    images = [sample(), sample((640, 480))]
    with site(tmp_path) as client:
        engine = client.app.state.engine
        for image in images:
            ingest(image, Metadata(), tmp_path, engine)
        merged = commit(client, "/merges", ids=[1, 2], target_id=1, media_id=2)
        with Session(engine) as db, db.begin():
            merge = db.get_one(MemeMerge, merged["id"])
            snapshot = deepcopy(merge.snapshot)
            for key in ("target", "source", "after"):
                del snapshot[key]["media"]["frame_count"]
                del snapshot[key]["media"]["duration_ms"]
            merge.snapshot = snapshot
        with Session(engine) as db:
            reserved, = reserved_files(db)
            assert (reserved.frame_count, reserved.duration_ms) == (1, None)
        commit(client, f"/merges/{merged['id']}/undo")
        for item_id, image in enumerate(images, 1):
            assert client.get(f"/library/{item_id}/image").content == image


def test_relist_merge_and_undo_require_both_real_gif_covers(tmp_path):
    raw = gif_bytes()
    with site(tmp_path) as client:
        rows: list[dict] = []
        for image in (raw, sample()):
            result = ingest(image, Metadata(), tmp_path, client.app.state.engine)
            rows.append({"id": result.id, "digest": sha256(image).hexdigest(), "previous": {}})
        assert client.post("/batch", json={"action": "trash", "rows": rows}).status_code == 200
        body = {"action": "restore", "rows": rows}
        small = tmp_path / "320/1.png"
        big = tmp_path / "640/1.png"
        saved = small.read_bytes()
        small.unlink()
        assert client.post("/batch", json=body).status_code == 409
        small.write_bytes(saved)
        for invalid in (raw, single_frame_apng(), sample((201, 200)), saved[:-3]):
            big.write_bytes(invalid)
            assert client.post("/batch", json=body).status_code == 409
            assert len(client.get("/library").json()["trash"]) == 2
        big.write_bytes(saved)

        def changed(db):
            lock_writes(db)
            # Even a second valid PNG cannot consume the first file's validation.
            later = tmp_path / "replacement"
            later.write_bytes(saved)
            later.replace(small)

        with patch("admin.manage.lock_writes", changed):
            assert client.post("/batch", json=body).status_code == 409
        assert len(client.get("/library").json()["trash"]) == 2
        assert client.post("/batch", json=body).status_code == 200
        options = {"ids": [1, 2], "target_id": 2, "media_id": 1}
        small.write_bytes(raw)
        assert client.post("/merges/preview", json=options).status_code == 409
        small.write_bytes(saved)
        merged = commit(client, "/merges", **options)
        undo = f"/merges/{merged['id']}/undo"
        big.write_bytes(single_frame_apng())
        assert client.post(undo + "/preview", json={}).status_code == 409
        big.write_bytes(saved)
        commit(client, undo)
