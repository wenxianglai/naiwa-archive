"""End-to-end evidence with an empty restore database and generated media only."""
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from admin.server import create_app as admin_app
from app.database import database_url
from app.main import create_app
from app.models import ArchiveItem, User, UserLike
from app.services.ingest import Metadata, ingest
from scripts import restore_drill as drill, storage_check
from tests.gif_samples import gif_bytes
from tests.stores import store
from tests.test_gif_admin import upload
from tests.test_gif_lifecycle import commit, replacement
from tests.test_ingest import sample
from tests.test_restore_drill import TARGET, edit_manifest, local_postgres as local_postgres, project as project, save


def test_inbox_and_damaged_gif(project):
    raw = gif_bytes()
    pending = project / "inbox/test.GIF"
    pending.write_bytes(raw)
    report = drill.run(save(project), TARGET, restore=True)
    assert report["counts"]["waiting"] == 2 and not report["errors"]
    pending.write_bytes(raw[:-4])
    result = drill.run(save(project), TARGET + "2", restore=True)
    assert result["status"] == "blocked" and "corrupt_inbox_gif" in result["errors"]


@pytest.mark.parametrize("raw, first, second", [
    (sample((50, 60)), "0.gif", "1.png"),
    (sample((50, 60)), "0.png", "1.gif"),
    (sample((50, 60), "RGB", "JPEG"), "0.gif", "1.jpeg"),
    (gif_bytes(), "0.jpg", "1.GIF"),
    (sample((50, 60)), "退回/太模糊/0.gif", "1.png"),
    (sample((50, 60)), ".hidden.gif", "1.png"),
    (sample((50, 60)), "other/0.gif", "1.png"),
])
def test_restore_prefers_valid_pending_copy_in_same_queue(project, raw, first, second):
    names = first, second
    for name in names:
        path = project / "inbox" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    folder = save(project)
    report = drill.run(folder, TARGET, restore=True)
    assert report["counts"]["waiting"] == 2 and not report["errors"]
    assert "corrupt_rejected_inbox_gif" not in report["warnings"]
    for name in names:
        assert (drill.destination(folder, TARGET) / "data/inbox" / name).read_bytes() == raw


def test_restore_does_not_substitute_rejected_copy_for_wrong_pending_name(project):
    raw = sample((50, 60))
    (project / "inbox/wrong.gif").write_bytes(raw)
    (project / "inbox/退回/太模糊/right.png").write_bytes(raw)
    report = drill.run(save(project), TARGET, restore=True)
    assert report["counts"]["waiting"] == 2 and "corrupt_inbox_gif" in report["errors"]


@pytest.mark.parametrize("names", [("bad.jpg",), ("bad.png",), ("bad.gif", "copy.png")])
def test_restore_damaged_gif_under_static_name_is_blocked(project, names):
    for name in names:
        (project / "inbox" / name).write_bytes(gif_bytes()[:-1])
    report = drill.run(save(project), TARGET, restore=True)
    assert report["status"] == "blocked" and "corrupt_inbox_gif" in report["errors"]


@pytest.mark.parametrize("problem", ["none", "damaged", "oversize"])
def test_restore_rejected_gif_keeps_bytes_and_warns_only_if_invalid(project, problem, monkeypatch):
    raw = gif_bytes()
    if problem == "damaged":
        raw = raw[:-1]
    if problem == "oversize":
        monkeypatch.setattr("app.services.gif.GIF_MAX_BYTES", len(raw) - 1)
    key = "inbox/退回/太模糊/rejected.gif"
    (project / key).write_bytes(raw)
    folder = save(project)
    report = drill.run(folder, TARGET, restore=True)
    assert report["counts"]["rejected"] == 2 and not report["errors"]
    assert ("corrupt_rejected_inbox_gif" in report["warnings"]) == (problem != "none")
    restored = drill.destination(folder, TARGET) / "data" / key
    assert restored.read_bytes() == raw
    restored.write_bytes(raw + b"!")
    with pytest.raises(ValueError, match="校验不一致"):
        drill.run(folder, TARGET, restore=False)


def test_legacy_inbox_baseline_excludes_unrelated_gif(project):
    (project / "inbox/ignored.gif").write_bytes(b"legacy")
    folder = save(project)
    edit_manifest(folder, lambda info: info.update(verification={
        "version": 1, "counts": {"waiting": 1, "accepted": 0, "rejected": 1}
    }))
    report = drill.run(folder, TARGET, restore=True)
    assert report["counts"]["waiting"] == 1 and not report["errors"]
    edit_manifest(folder, lambda info: info.pop("verification"))
    report = drill.run(folder, TARGET + "2", restore=True)
    assert report["warnings"] and not report["errors"]


@pytest.mark.parametrize("local_postgres", ["pg_0019"], indirect=True)
def test_legacy_database_still_ignores_unrelated_gif(project, local_postgres):
    (project / "inbox/ignored.gif").write_bytes(b"legacy")
    report = drill.run(save(project, full=True), TARGET, restore=True, trusted=True)
    assert report["counts"]["waiting"] == 1 and not report["errors"]


def test_storage_checks_original_animation_and_both_covers(tmp_path):
    raw = gif_bytes()
    with store(tmp_path) as engine:
        ingest(raw, Metadata(), tmp_path, engine)
        report = storage_check.scan(tmp_path, engine)
        assert (report.originals, report.previews, report.errors, report.warnings) == (1, 2, [], [])
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).frame_count = 3
        (tmp_path / "320/1.png").unlink()
        (tmp_path / "640/1.png").write_bytes(raw)
        assert {e.code for e in storage_check.scan(tmp_path, engine).errors} == {
            "missing_preview", "corrupt_preview", "animation_mismatch"
        }
        (tmp_path / "original/1.gif").write_bytes(raw[:-4])
        assert {"hash_mismatch", "size_mismatch", "corrupt_original"} <= {
            e.code for e in storage_check.scan(tmp_path, engine).errors
        }


def test_full_mixed_admin_to_postgres_restore(project, local_postgres):
    source = local_postgres
    media = project / "media"
    app = admin_app(media, engine=source, inbox=project / "inbox", cloud=True)
    raw, jpeg, hidden = gif_bytes(loop=3), sample((200, 200), "RGB", "JPEG"), gif_bytes(marker=2)
    labels = {"tag": ["测试"], "series": "合集", "name": "透明动画"}
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-Naiwa-Admin": "1"}) as client:
        for ident, data, name in [(1, jpeg, "still.jpg"), (2, raw, "动图.gif"), (3, hidden, "隐藏.gif")]:
            digest = upload(client, data, name)["digest"]
            response = client.post(f"/inbox/{digest}/accept", json=labels if ident == 2 else {})
            assert response.status_code == 200 and response.json()["id"] == ident, response.text
        former = gif_bytes(marker=8)
        replacement(client, jpeg, former, name="替换.gif")
        replacement(client, former, sample((201, 100)), name="替换.png")
        # Simulate a retained Inbox copy of a previous version. It must stay accepted.
        (project / "inbox/替换.gif").write_bytes(former)
        assert client.get("/status").json()["waiting"] == 1
    with Session(source) as db, db.begin():
        db.add(User(username="测试", login_name="test", password_hash="unused"))
        db.flush()
        db.add(UserLike(user_id=1, meme_id=2))
        db.get_one(ArchiveItem, 2).likes = 1
        db.get_one(ArchiveItem, 3).deleted_at = datetime.now(timezone.utc)

    folder = save(project, full=True)
    result = drill.run(folder, TARGET, restore=True, trusted=True)
    assert result["errors"] == [] and result["revision"] == "pg_0020"
    assert result["counts"]["published"] == 2 and result["counts"]["deleted"] == 1
    assert result["counts"]["waiting"] == 1 and result["media"]["history"] >= 4
    assert drill.run(folder, TARGET, restore=False) == result
    restored = drill.destination(folder, TARGET) / "data/media"
    assert restored != media and (restored / "original/1.jpg").read_bytes() == jpeg
    assert next((restored / "original").glob("1-*.gif")).read_bytes() == former
    target = create_engine(database_url().set(database=TARGET))
    try:
        with Session(target) as db:
            assert db.execute(select(UserLike.user_id, UserLike.meme_id)).all() == [(1, 2)]
            assert db.get_one(ArchiveItem, 2).sha256 == sha256(raw).hexdigest()
        with TestClient(create_app(restored, engine=target), base_url="https://localhost/api/v1/",
                        client=("127.0.0.1", 50000)) as public:
            page = public.get("memes?media_type=gif").json()
            assert page.get("total") == 1, page
            item, = page["data"]
            expected = dict(**labels, id=2, likes=1, width=200, height=200, animated=True,
                            frame_count=2, duration_ms=160, media_type="gif")
            assert {k: item[k] for k in expected} == expected
            for size in ("320", "640"):
                response = public.get("memes/2/image", params={"size": size})
                assert response.headers["content-type"] == "image/png"
                with Image.open(BytesIO(response.content)) as cover:
                    assert cover.format == "PNG" and cover.size == (200, 200)
                    assert not getattr(cover, "is_animated", False)
                    pixel = cover.getpixel((0, 0))
                    assert isinstance(pixel, tuple) and pixel[3] == 0
            response = public.get("memes/2/image?download=true")
            assert response.content == raw and response.headers["content-type"] == "image/gif"
            assert response.headers["content-disposition"].endswith('.gif"')
            with Image.open(BytesIO(response.content)) as animation:
                assert getattr(animation, "n_frames") == 2 and animation.info["loop"] == 3
                animation.seek(1)
                animation.load()
            for suffix in ("", "/image", "/image?size=320", "/image?download=true"):
                assert public.get("memes/3" + suffix).status_code == 404
    finally:
        target.dispose()
        source.dispose()


def test_full_restore_preserves_borrowed_gif_for_undo(project, local_postgres):
    source = local_postgres
    root = project / "media"
    original = gif_bytes(frames=3)
    current = sample((42, 21))
    for content in (sample(), original):
        ingest(content, Metadata(), root, source)
    app = admin_app(root, engine=source, inbox=project / "inbox", cloud=True)
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-Naiwa-Admin": "1"}) as client:
        merged = commit(client, "/merges", ids=[1, 2], target_id=1, media_id=2)
        replacement(client, original, current, name="still.png")
    folder = save(project, full=True)
    report = drill.run(folder, TARGET, restore=True, trusted=True)
    assert report["errors"] == [] and report["media"]["history"] >= 3
    restored = drill.destination(folder, TARGET) / "data"
    target = create_engine(database_url().set(database=TARGET))
    try:
        app = admin_app(restored / "media", engine=target, inbox=restored / "inbox", cloud=True)
        with TestClient(app, base_url="http://127.0.0.1", headers={"X-Naiwa-Admin": "1"}) as client:
            commit(client, f"/merges/{merged['id']}/undo", resolve={"media": "current"})
            assert client.get("/library/1/image").content == current
            assert client.get("/library/2/image").content == original
            for size in ("320", "640"):
                assert client.get("/library/2/image?size=" + size).content == (root / size / "2.png").read_bytes()
        with Session(target) as db:
            assert db.get_one(ArchiveItem, 2).frame_count == 3
            assert db.get_one(ArchiveItem, 2).merged_into_id is None
        with Session(source) as db:
            assert db.get_one(ArchiveItem, 2).merged_into_id == 1
    finally:
        target.dispose()
        source.dispose()
