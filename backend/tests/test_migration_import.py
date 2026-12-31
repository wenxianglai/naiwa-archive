"""C2 uses a separate destination and the actual C1 exporter."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin import inbox, manage
from app.models import ArchiveItem, Tag, User
from app.services.ingest import Metadata, ingest
from scripts import migration_import as importer
from scripts.backup_bundle import checksum, read_drafts
from scripts.migration_package import encode, package
from tests.stores import store
from tests.test_ingest import sample
from tests.test_migration import snapshot


@pytest.fixture()
def libraries(tmp_path):
    source, target = tmp_path / "from", tmp_path / "to"
    target.mkdir(mode=0o700)
    with store(source) as left, store(target / "media") as right:
        if right.dialect.name == "sqlite":
            for engine in (left, right):
                with engine.begin() as conn:
                    conn.exec_driver_sql("CREATE TABLE alembic_version (version_num text)")
                    conn.exec_driver_sql("INSERT INTO alembic_version VALUES ('pg_0019')")
        yield source, left, target, right


def apply(path, target, engine):
    return importer.run(path, target, engine, confirm=checksum(path))


def admin_client(target, engine):
    app = FastAPI()
    app.include_router(inbox.routes(target / "media", engine, target / "inbox"))
    app.include_router(manage.routes(target / "media", engine))
    return TestClient(app)


def replace_original(client, key, digest):
    client.put(f"/library/{key}/image", content=sample((105, 74)),
               headers={"X-Previous-Digest": digest, "Content-Type": "application/octet-stream"}).raise_for_status()


def test_missing_destination_history_blocks_both_kinds_of_new_item(libraries, tmp_path):
    source, left, target, right = libraries
    old = sample((101, 71))
    ingest(old, Metadata(), source, left)
    ingest(old, Metadata(), target / "media", right)
    queue = tmp_path / "queue"
    queue.mkdir()
    (queue / "new.png").write_bytes(sample((20, 20)))
    path, _ = package(left, source, "local", tmp_path / "out", queue=queue)
    with admin_client(target, right) as client:
        replace_original(client, 1, sha256(old).hexdigest())
    assert importer.run(path, target, right)["counts"] == {"history": 1, "queue": 1}
    original = target / "media/original/1.png"
    original.unlink()
    dry = importer.run(path, target, right)
    assert dry["incompleteHistoryIds"] == [1]
    assert dry["counts"] == {"incomplete_history": 2}
    with pytest.raises(ValueError, match="历史不完整"):
        apply(path, target, right)
    assert not (target / "reports").exists()
    assert not list((target / "inbox").glob("*.png"))
    with Session(right) as db:
        assert list(db.scalars(select(ArchiveItem.id))) == [1]
    original.write_bytes(old)
    assert apply(path, target, right)["counts"] == {"history": 1, "queued": 1}


def test_preview_apply_and_replay(libraries, tmp_path):
    source, left, target, right = libraries
    a, b = sample((800, 400)), sample((30, 20))
    ingest(a, Metadata(name="来自本机", tag=["艺术", "经典"], series="绘画"), source, left)
    ingest(b, Metadata(name="改名", tag=["新增"]), source, left)
    with Session(left) as db, db.begin():
        db.get_one(ArchiveItem, 1).likes = 23
        db.add(User(username="private", password_hash="private"))
    ingest(b, Metadata(name="保留", tag=["经典"], series="绘画"), target / "media", right)
    path, _ = package(left, source, "local", tmp_path / "out")
    before = snapshot(target, right)
    dry = importer.run(path, target, right)
    assert dry["counts"] == {"publish": 1, "conflict": 1}
    assert dry["items"][0]["targetId"] is None
    assert dry["items"][1]["targetId"] == 1
    assert dry["newTags"] == ["艺术"] and dry["newSeries"] == []
    with pytest.raises(ValueError):
        importer.run(path, target, right, confirm="0" * 64)
    assert snapshot(target, right) == before
    result = apply(path, target, right)
    assert result["counts"] == {"imported": 1, "conflict": 1}
    assert result["items"][0]["targetId"] == 2
    assert (target / "media/original/2.png").read_bytes() == a
    assert (target / "media/320/2.png").is_file()
    assert (target / "media/640/2.png").is_file()
    assert apply(path, target, right)["counts"] == {"duplicate": 1, "conflict": 1}
    with Session(right) as db:
        original, added = db.scalars(select(ArchiveItem).order_by(ArchiveItem.id)).all()
        assert (original.name, original.tag, original.series) == ("保留", ["经典"], "绘画")
        assert (added.name, added.tag, added.series, added.likes) == ("来自本机", ["艺术", "经典"], "绘画", 0)
        assert set(db.scalars(select(Tag.name))) == {"艺术", "经典"}
        assert not db.scalar(select(User.id))
    reports = [json.loads(p.read_text()) for p in target.glob("reports/*/result.json")]
    assert len(reports) == 2 and result in reports


def test_waiting_and_drafts(libraries, tmp_path):
    source, left, target, right = libraries
    queue = tmp_path / "queue"
    queue.mkdir()
    records: list[dict] = []
    for i in range(4):
        raw = sample((10, i + 1))
        (queue / f"{i}.png").write_bytes(raw)
        records.append(dict(digest=sha256(raw).hexdigest(), tag=["艺术", "经典"], series="系列"))
    records[1]["name"] = None
    records[2]["name"] = "自定义"
    drafts = tmp_path / "drafts.json"
    drafts.write_bytes(encode(dict(format="naiwa.drafts", version=1, exportedAt="2026-01-01T00:00:00Z",
                                   records=records[:3])))
    path, _ = package(left, source, "local", tmp_path / "out", queue=queue, drafts=drafts)
    assert apply(path, target, right)["counts"] == {"queued": 4}
    assert apply(path, target, right)["counts"] == {"waiting": 4}
    assert len(list((target / "inbox").glob("*.png"))) == 4
    saved, = target.glob("reports/*/drafts.json")
    _, parsed = read_drafts(saved)
    assert [draft.model_dump(exclude_unset=True) for draft in parsed.values()] == records[:3]
    with Session(right) as db:
        assert db.scalar(select(ArchiveItem.id)) is None
        assert db.scalar(select(Tag.id)) is None


def test_prior_versions_and_moderation_are_protected(libraries, tmp_path):
    source, left, target, right = libraries
    images = [sample((30, i)) for i in range(1, 8)]
    for i, raw in enumerate(images[:4]):
        ingest(raw, Metadata(), source, left, previous=images[5] if i == 2 else None)
    ingest(images[0], Metadata(), target / "media", right)
    ingest(images[4], Metadata(), target / "media", right, previous=images[1])
    with Session(right) as db, db.begin():
        db.get_one(ArchiveItem, 1).deleted_at = datetime.now(timezone.utc)
    rejected = target / "inbox/退回/重复了"
    rejected.mkdir(parents=True)
    (rejected / "test.png").write_bytes(images[3])
    path, _ = package(left, source, "local", tmp_path / "out")
    assert apply(path, target, right)["counts"] == {"deleted": 1, "history": 1, "source_history": 1, "rejected": 1}
    with Session(right) as db:
        assert list(db.scalars(select(ArchiveItem.id).order_by(ArchiveItem.id))) == [1, 2]


def test_interrupted_after_commit(libraries, tmp_path, monkeypatch):
    source, left, target, right = libraries
    for i in range(2):
        ingest(sample((31, 10 + i)), Metadata(), source, left)
    path, _ = package(left, source, "local", tmp_path / "out")

    def interrupted(*args, **kwargs):
        ingest(*args, **kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(importer, "ingest", interrupted)
        with pytest.raises(KeyboardInterrupt):
            apply(path, target, right)
    progress, = target.glob("reports/*/progress.jsonl")
    assert json.loads(progress.read_text())["status"] == "applying"
    result = apply(path, target, right)
    assert result["counts"] == {"duplicate": 1, "imported": 1}
    assert [item["targetId"] for item in result["items"]] == [1, 2]


@pytest.mark.parametrize("change", ["extra", "bad_hash", "false_size", "state", "revision", "missing", "duplicate"])
def test_validate_every_member_before_writing(libraries, tmp_path, change):
    source, left, target, right = libraries
    for i in range(2):
        ingest(sample((31, 10 + i)), Metadata(), source, left)
    path, _ = package(left, source, "local", tmp_path / "out")
    with ZipFile(path) as archive:
        files = {key: archive.read(key) for key in archive.namelist()}
    last = list(files)[1]
    if change == "extra":
        files["../extra"] = b"extra"
    if change == "missing":
        del files[last]
    if change in ("false_size", "state"):
        doc = json.loads(files["catalog.json"])
        doc["items"][-1].update({"width": 99} if change == "false_size" else {"state": "deleted"})
        files["catalog.json"] = encode(doc)
    if change == "revision":
        files["manifest.json"] = encode(dict(json.loads(files["manifest.json"]), schemaRevision="pg_9999"))
    files["checksums.json"] = encode({k: sha256(v).hexdigest() for k, v in files.items() if k != "checksums.json"})
    if change == "bad_hash":
        files[last] += b"x"
    with ZipFile(path, "w") as archive:
        for key, raw in files.items():
            archive.writestr(key, raw)
        if change == "duplicate":
            with pytest.warns(UserWarning):
                archive.writestr(last, files[last])
    before = snapshot(target, right)
    with pytest.raises(ValueError):
        apply(path, target, right)
    assert snapshot(target, right) == before


def test_cli_guards_and_offline_validation(libraries, tmp_path, monkeypatch, capsys):
    source, left, target, right = libraries
    ingest(sample(), Metadata(), source, left)
    path, _ = package(left, source, "local", tmp_path / "out")
    monkeypatch.setattr(importer, "create_engine", lambda *a, **kw: pytest.fail("unexpected connection"))
    monkeypatch.setenv("NAIWA_PRODUCTION", "1")
    assert importer.main(["validate", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["packageSha256"] == checksum(path)
    for mode in ("apply", "dry-run"):
        with pytest.raises(SystemExit):
            importer.main([mode, str(path)])
    args = ["apply", str(path), "--sandbox", str(target)]
    with pytest.raises(SystemExit):
        importer.main(args)
    assert importer.main([*args, "--confirm", checksum(path)]) == 1
    monkeypatch.setenv("NAIWA_PRODUCTION", "0")
    assert importer.main([*args, "--confirm", checksum(path)]) == 1
    assert not (target / "reports").exists()


def test_wrong_destination_revision_blocks_changes(libraries, tmp_path):
    source, left, target, right = libraries
    ingest(sample(), Metadata(), source, left)
    path, _ = package(left, source, "local", tmp_path / "out")
    with right.begin() as db:
        db.exec_driver_sql("UPDATE alembic_version SET version_num='pg_0018'")
    with pytest.raises(ValueError, match="pg_0019"):
        apply(path, target, right)
    assert not (target / "reports").exists()
    assert not (target / "media/original").exists()
