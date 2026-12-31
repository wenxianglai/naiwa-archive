"""Check package scope, metadata, byte integrity and failure atomicity."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest
from sqlalchemy.orm import Session

from admin.merges import Manual, ManualCommit, merge
from app.models import ArchiveItem, User
from app.services.ingest import Metadata, ingest
from scripts import migration, migration_package as package, migration_validation as validation
from scripts.migration_preview import Catalog, compare
from tests.stores import store
from tests.test_ingest import sample
from tests.test_migration import snapshot


@pytest.fixture()
def gallery(tmp_path):
    root = tmp_path / "图库"
    output = tmp_path / "导出 目录"
    with store(root) as engine:
        if engine.dialect.name == "sqlite":
            with engine.begin() as conn:
                conn.exec_driver_sql("CREATE TABLE alembic_version (version_num text)")
                conn.exec_driver_sql("INSERT INTO alembic_version VALUES ('pg_0019')")
        yield engine, root, output


def test_package_round_trip_scope_and_privacy(gallery, tmp_path):
    engine, root, output = gallery
    original = sample((80, 24), "RGB", "JPEG")
    history = sample((23, 64))
    ingest(original, Metadata(name="不发奶龙从我做起", tag=["艺术", "经典"], series="测试合集"),
           root, engine, previous=history)
    for i in range(2, 6):
        ingest(sample((30, i)), Metadata(name=f"图{i}"), root, engine)
    with Session(engine) as db, db.begin():
        db.add(User(username="PRIVATE_USER", password_hash="PRIVATE_HASH"))
        db.get_one(ArchiveItem, 1).likes = 40
        db.get_one(ArchiveItem, 3).deleted_at = datetime.now(timezone.utc)
        db.get_one(ArchiveItem, 4).merged_into_id = 1
        pending = db.get_one(ArchiveItem, 5)
        pending.deleted_at = datetime.now(timezone.utc)
        pending.review_pending = True
    before = snapshot(root, engine)
    path, manifest = package.package(engine, root, "mac", output)
    assert snapshot(root, engine) == before
    assert manifest["schemaRevision"] == "pg_0019"
    assert manifest["published"] == 2 and manifest["waiting"] == 0 and manifest["withHistory"] == 1
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        assert json.loads(archive.read("manifest.json")) == manifest
        sums = json.loads(archive.read("checksums.json"))
        assert set(sums) == set(archive.namelist()) - {"checksums.json"}
        assert len(sums) == 4
        for key, value in sums.items():
            assert sha256(archive.read(key)).hexdigest() == value
        assert archive.read(f"originals/{sha256(original).hexdigest()}.jpg") == original
        raw = archive.read("catalog.json")
        items = json.loads(raw)["items"]
        assert [i["id"] for i in items] == [1, 2]
        assert items[0]["metadata"] == {"name": "不发奶龙从我做起", "tag": ["艺术", "经典"], "series": "测试合集"}
        assert items[0]["previous"] == [sha256(history).hexdigest()]
        assert all(token not in raw for token in (b"PRIVATE", b"likes", b"password", b"contributor"))
        catalog = tmp_path / "catalog.json"
        catalog.write_bytes(raw)
        assert len(migration.load(catalog).items) == 2
    second, info = package.package(engine, root, "mac", output, ids={2})
    assert second != path and path.exists() and info["items"] == 1
    with ZipFile(second) as archive:
        assert json.loads(archive.read("catalog.json"))["items"][0]["id"] == 2
    for i in (3, 4, 5, 100):
        with pytest.raises(ValueError, match="未上架"):
            package.package(engine, root, "mac", output, ids={1, i})
    assert len(list(output.iterdir())) == 2


@pytest.mark.parametrize("ids", [None, {1}])
def test_merge_target_still_requires_review(gallery, ids):
    engine, root, output = gallery
    ingest(sample((52, 50)), Metadata(), root, engine)
    base = migration.export(engine, root, "base")
    ingest(sample((21, 22)), Metadata(), root, engine)
    change = Manual(ids=[1, 2], target_id=1, media_id=1)
    preview = merge(root, engine, change)
    merge(root, engine, ManualCommit(**change.model_dump(exclude_unset=True),
                                    revision=preview["revision"], operation_id="merge-test"))

    path, info = package.package(engine, root, "other", output, ids=ids)
    with ZipFile(path) as archive:
        catalog = Catalog.model_validate_json(archive.read("catalog.json"))
    assert [item.id for item in catalog.items] == [1]
    assert compare(base, catalog)["rows"][0]["suggestion"] == "review"
    assert info["withHistory"] == info["incompleteHistory"] == 1


@pytest.mark.parametrize("missing", ["storage", "previous"])
def test_inbox_only_requires_replacement_history(gallery, tmp_path, missing):
    engine, root, output = gallery
    queue = tmp_path / "待审"
    queue.mkdir()
    old, new = sample((30, 30)), sample((50, 60))
    (queue / "旧图.png").write_bytes(old)
    (queue / "新图.png").write_bytes(new)
    path, info = package.package(engine, root, "source", output, queue=queue, inbox_only=True)
    assert info["waiting"] == 2

    ingest(sample(), Metadata(), root, engine)
    with Session(engine) as db, db.begin():
        row = db.get_one(ArchiveItem, 1)
        row.media_version = "a" * 32
        original = root / "original/1.png"
        original.rename(root / row.media_key("original"))
        original.write_bytes(old)
    valid, info = package.package(engine, root, "source", output, queue=queue, inbox_only=True)
    with ZipFile(valid) as archive:
        items = json.loads(archive.read("catalog.json"))["items"]
        assert [item["sha256"] for item in items] == [sha256(new).hexdigest()]

    if missing == "storage":
        root = tmp_path / "未挂载"
    else:
        original.unlink()
    with pytest.raises(ValueError, match="历史"):
        package.package(engine, root, "source", output, queue=queue, inbox_only=True)
    assert set(output.iterdir()) == {path, valid}


def test_queue_scope_history_and_draft_matching(gallery, tmp_path):
    engine, root, output = gallery
    queue = tmp_path / "待审"
    rejected = queue / "退回" / "重复了"
    rejected.mkdir(parents=True)
    originals = [sample((40, i)) for i in range(1, 7)]
    ingest(originals[0], Metadata(), root, engine, previous=originals[1])
    for i, data in enumerate(originals[:5]):
        (queue / f"私人文件名{i}.png").write_bytes(data)
    (queue / "副本.png").write_bytes(originals[2])
    (rejected / "拒绝.png").write_bytes(originals[5])
    (queue / ".private.png").write_bytes(b"not an image")
    drafts = tmp_path / "草稿.json"
    rows = [{"digest": sha256(image).hexdigest(), "tag": ["模式", "大笑"], "series": None}
            for image in (originals[2], originals[3], originals[5])]
    rows[1]["name"] = None
    drafts.write_text(json.dumps(dict(format="naiwa.drafts", version=1, exportedAt="2026-01-01T00:00:00Z",
                                      records=rows)), encoding="utf-8")
    path, info = package.package(engine, root, "source", output, queue=queue, drafts=drafts)
    assert (info["published"], info["waiting"], info["draftsMatched"]) == (1, 3, 2)
    with ZipFile(path) as archive:
        assert sum(n.startswith("inbox/") for n in archive.namelist()) == 3
        raw = archive.read("catalog.json").decode()
        assert "私人文件名" not in raw and sha256(originals[5]).hexdigest() not in raw
        items = json.loads(raw)["items"]
        assert all(p["state"] == "waiting" and p["id"] is None for p in items[1:])
        assert items[1]["metadata"]["name"] == {"mode": "default"}
        assert items[2]["metadata"]["name"] is None
        assert items[3]["metadata"] is None
    path, info = package.package(engine, root, "source", output, queue=queue, inbox_only=True)
    assert info["items"] == info["waiting"] == 3
    with ZipFile(path) as archive:
        assert not any(n.startswith("originals/") for n in archive.namelist())
    (queue / "bad.jpg").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="无法解码"):
        package.package(engine, root, "source", output, queue=queue)
    assert len(list(output.iterdir())) == 2


def test_source_failure_and_interruption_never_publish(gallery, monkeypatch):
    engine, root, output = gallery
    original = sample()
    ingest(original, Metadata(), root, engine)
    path = root / "original" / "1.png"
    path.write_bytes(original[:-1] + b"x")
    with pytest.raises(ValueError, match="SHA-256"):
        package.package(engine, root, "mac", output)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        package.package(engine, root, "mac", output)
    path.write_bytes(original)
    with pytest.raises(ValueError, match="互相包含"):
        package.package(engine, root, "mac", root / "packages")
    with Session(engine) as db, db.begin():
        db.get_one(ArchiveItem, 1).width += 1
    with pytest.raises(ValueError, match="尺寸"):
        package.package(engine, root, "mac", output)
    with Session(engine) as db, db.begin():
        db.get_one(ArchiveItem, 1).width -= 1

    def stop(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(package, "verify_written", stop)
    with pytest.raises(KeyboardInterrupt):
        package.package(engine, root, "mac", output)
    assert not list(output.iterdir()) and path.read_bytes() == original


def test_validate_cli_before_connecting(monkeypatch):
    monkeypatch.setattr(package, "database", lambda: pytest.fail("unexpected DB"))
    for args in (["--ids", "0"], ["--ids", "1,1"], ["--ids", "1,x"], ["--ids", "1", "--include-inbox"],
                 ["--drafts", "drafts.json"], ["--inbox-only", "--include-inbox"]):
        with pytest.raises(SystemExit) as exc:
            package.main(args)
        assert exc.value.code == 2


def test_export_refuses_unsupported_source_revision(gallery):
    engine, root, output = gallery
    ingest(sample(), Metadata(), root, engine)
    with engine.begin() as db:
        db.exec_driver_sql("UPDATE alembic_version SET version_num='pg_0018'")
    with pytest.raises(ValueError, match="pg_0019"):
        package.package(engine, root, "local", output)
    assert not output.exists() or not list(output.iterdir())


@pytest.mark.parametrize("limit", ["member", "total"])
def test_export_enforces_same_size_boundaries_as_import(gallery, tmp_path, monkeypatch, limit):
    engine, root, output = gallery
    queue = tmp_path / "queue"
    queue.mkdir()
    raw = sample((62, 62), compress_level=0)
    (queue / "picture.png").write_bytes(raw)
    original, _ = package.package(engine, root, "local", output, queue=queue)
    with ZipFile(original) as archive:
        total = sum(i.file_size for i in archive.infolist())
    # Exercise both sides of the limit with small fixtures. Total includes all three JSON files.
    field, boundary = ("LIMIT", len(raw)) if limit == "member" else ("TOTAL_LIMIT", total)
    monkeypatch.setattr(validation, field, boundary)
    with ZipFile(original) as archive:
        assert len(validation.validate(archive).items) == 1
    monkeypatch.setattr(validation, field, boundary - 1)
    with ZipFile(original) as archive, pytest.raises(ValueError):
        validation.validate(archive)
    if limit == "total":
        # The next export may have a shorter fractional timestamp.
        monkeypatch.setattr(validation, field, total - 100)
    with pytest.raises(ValueError):
        package.package(engine, root, "local", output, queue=queue)
    assert list(output.iterdir()) == [original]


def test_zip_validation_rejects_bad_checksum_and_unexpected_member(tmp_path):
    path = tmp_path / "test.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", b"test")
    with pytest.raises(ValueError, match="校验失败"):
        package.verify_written(path, {"manifest.json": "0" * 64})
    with pytest.raises(ValueError, match="文件列表"):
        package.verify_written(path, {})
