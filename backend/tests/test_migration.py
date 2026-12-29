"""Two isolated libraries, no writes to the developer's database or review queue."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ArchiveItem, Base, User
from app.services.ingest import Metadata, _store_approved as ingest
from scripts import migration
from scripts.migration_preview import Catalog, compare
from tests.stores import store
from tests.test_ingest import sample


def snapshot(root, engine):
    with Session(engine) as db:
        rows = {name: sorted(map(repr, db.execute(select(table)).all()))
                for name, table in Base.metadata.tables.items()}
    files = {path: (path.stat().st_mtime_ns, path.read_bytes()) for path in root.rglob("*") if path.is_file()}
    return rows, files


def test_two_libraries(tmp_path):
    left, right = tmp_path / "a", tmp_path / "b"
    queue = right / "inbox"
    reject = queue / "退回/重复了"
    reject.mkdir(parents=True)
    images = [sample((i, 15)) for i in range(20, 30)]
    with store(left) as a, store(right) as b:
        ingest(images[0], Metadata(tag=["笑", "经典"]), left, a)
        ingest(images[1], Metadata(name="名称", series="合集"), left, a)
        ingest(images[2], Metadata(), left, a, previous=images[3])
        ingest(images[4], Metadata(), left, a)
        ingest(images[5], Metadata(), left, a)
        with Session(a) as db, db.begin():
            db.add(User(username="PRIVATE", password_hash="HIDDEN"))
            db.get_one(ArchiveItem, 1).likes = 50
            db.get_one(ArchiveItem, 5).deleted_at = datetime.now(timezone.utc)
        ingest(images[1], Metadata(name="另一名称", tag=["新"], series=None), right, b)
        ingest(images[3], Metadata(), right, b)
        ingest(images[6], Metadata(), right, b)
        ingest(images[7], Metadata(), right, b)
        ingest(images[5], Metadata(), right, b)
        ingest(images[0], Metadata(tag=["经典", "笑"]), right, b)
        ingest(images[8], Metadata(), right, b)
        (right / "original/4.png").unlink()
        (reject / "私人文件名.png").write_bytes(images[4])
        (queue / "已通过.png").write_bytes(images[0])
        (queue / "一.png").write_bytes(images[9])
        (queue / "二.png").write_bytes(images[9])
        before = snapshot(left, a), snapshot(right, b)
        base = migration.export(a, left, "mac")
        assert len(migration.export(b, right, "peer").items) == 7
        other = migration.export(b, right, "peer", queue)
        assert len(other.items) == 9
        assert before == (snapshot(left, a), snapshot(right, b))

    report = compare(base, other)
    assert compare(base, other) == report
    assert report["counts"]["id_collision"] == 4
    assert report["counts"]["new"] == 3
    assert not report["base_issues"]
    rows = report["rows"]
    assert rows[0]["matched"]["id"] == 2 and rows[0]["collision"]["id"] == 1
    assert rows[0]["flags"] == ["id_collision", "identical", "metadata", "review"]
    assert rows[0]["differences"]["tag"] == {"base": [], "incoming": ["新"]}
    assert set(rows[0]["differences"]) == {"tag", "series", "name"}
    assert rows[1]["related"][0]["id"] == 3 and "new" not in rows[1]["flags"]
    assert rows[2]["flags"] == ["id_collision", "new", "review"]
    assert "missing" in rows[3]["flags"]
    assert rows[4]["matched"]["state"] == "deleted" and "state" in rows[4]["flags"]
    assert rows[5]["suggestion"] == "reuse" and rows[5]["proposed_base_id"] == 1
    assert rows[6]["suggestion"] == "new" and rows[6]["proposed_base_id"] is None
    assert rows[7]["incoming"]["state"] == "waiting" and rows[7]["suggestion"] == "review"
    assert rows[8]["incoming"]["state"] == "rejected" and "state" in rows[8]["flags"]
    assert compare(other, base)["base_issues"][0]["issues"] == ["missing"]
    assert compare(other, base)["rows"][2]["related"][0]["id"] == 2
    shared = base.model_dump_json() + other.model_dump_json() + json.dumps(report, ensure_ascii=False)
    for value in ("PRIVATE", "HIDDEN", "likes", "私人文件名", str(tmp_path), "password", "session"):
        assert value not in shared


def test_drafts_and_invalid_files(tmp_path):
    folder = tmp_path / "inbox"
    folder.mkdir()
    raw = sample()
    (folder / "1.png").write_bytes(raw)
    (folder / "2.jpg").write_bytes(b"bad")
    digest = sha256(raw).hexdigest()
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps({
        "format": "naiwa.drafts", "version": 1, "exportedAt": datetime.now(timezone.utc).isoformat(),
        "records": [{"digest": digest, "name": "草稿", "tag": ["表情"], "series": "新"},
                    {"digest": "a"*64, "name": "无关", "tag": [], "series": None}],
    }))
    with store(tmp_path) as engine:
        with pytest.raises(ValueError, match="include-inbox"):
            migration.export(engine, tmp_path, "mac", drafts=drafts)
        cat = migration.export(engine, tmp_path, "mac", folder, drafts)
        assert cat.items[0].metadata and cat.items[0].metadata.name == "草稿"
        assert "无关" not in cat.model_dump_json()
        assert cat.items[1].issue == "invalid"
        try:
            (folder / "3.png").symlink_to(drafts)
        except OSError:
            pytest.skip("symlinks unavailable")
        with pytest.raises(ValueError):
            migration.export(engine, tmp_path, "mac", folder)


def test_compare_default_and_cleared_draft_names(tmp_path):
    queue = tmp_path / "inbox"
    queue.mkdir()
    raw = sample()
    (queue / "私人文件名.png").write_bytes(raw)
    record = dict(digest=sha256(raw).hexdigest(), tag=["表情"], series=None)
    catalogs = []
    with store(tmp_path) as engine:
        for source, row in (("legacy", record), ("cleared", dict(record, name=None))):
            drafts = tmp_path / "drafts.json"
            drafts.write_text(json.dumps(dict(format="naiwa.drafts", version=1,
                                              exportedAt="2026-12-28T13:00:00Z", records=[row])))
            catalog = migration.export(engine, tmp_path, source, queue, drafts)
            path = tmp_path / f"{source}.json"
            path.write_bytes(catalog.model_dump_json().encode())
            assert "私人文件名" not in path.read_text(encoding="utf-8")
            catalogs.append(migration.load(path))

    legacy, cleared = catalogs
    forward = compare(legacy, cleared)["rows"][0]
    assert "metadata" in forward["flags"]
    assert forward["differences"]["name"] == {"base": {"mode": "default"}, "incoming": None}
    reverse = compare(cleared, legacy)["rows"][0]
    assert reverse["differences"]["name"] == {"base": None, "incoming": {"mode": "default"}}
    assert not compare(legacy, legacy.model_copy(update={"source": "copy"}))["rows"][0]["differences"]


def test_history_and_damaged_files(tmp_path):
    old = sample()
    with store(tmp_path) as engine:
        ingest(sample((29, 20)), Metadata(), tmp_path, engine, previous=old)
        ingest(sample((30, 20)), Metadata(), tmp_path, engine)
        ingest(sample((31, 20)), Metadata(), tmp_path, engine)
        with Session(engine) as db, db.begin():
            db.get_one(ArchiveItem, 3).merged_into_id = 1
        for path in (tmp_path / "original").glob("1-*.png"):
            if path.read_bytes() == old:
                path.unlink()
        (tmp_path / "original/2.png").write_bytes(b"changed")
        cat = migration.export(engine, tmp_path, "a")
    empty = cat.model_copy(update={"items": [], "source": "b"})
    rows = compare(empty, cat)["rows"]
    assert "incomplete_history" in rows[0]["flags"]
    assert "checksum_mismatch" in rows[1]["flags"]
    assert rows[2]["incoming"]["merged_into"] == 1
    assert all(r["suggestion"] == "review" for r in rows)
    missing = cat.model_copy(update={"items": cat.items[2:]})
    assert "incomplete_history" in compare(empty, missing)["rows"][0]["flags"]


def tiny(source: str) -> Catalog:
    return Catalog.model_validate(dict(
        format="naiwa.catalog", version=1, source=source, includes_inbox=False, includes_drafts=False,
        exported_at="2026-12-28T13:00:00Z", items=[dict(
            id=1, sha256="1"*64, state="published", width=100, height=100,
            metadata=dict(name=None, tag=[], series=None), dhash="abcd1234abcd1234", issue=None)]))


def test_similar_high_resolution_is_still_a_candidate():
    a, b = tiny("left"), tiny("right")
    b.items[0].sha256 = "2"*64
    b.items[0].width = b.items[0].height = 900
    row = compare(a, b)["rows"][0]
    assert row["flags"] == ["id_collision", "new", "review", "similar"]
    assert row["similar"]["distance"] == 0 and row["proposed_base_id"] is None


def test_offline_cli(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(migration, "database", lambda: pytest.fail("unexpected DB access"))
    output = tmp_path / "output"
    monkeypatch.setattr(migration, "OUTPUT", output)
    a, b = (migration.save(name, tiny(name).model_dump()) for name in ("a", "b"))
    monkeypatch.setattr(sys, "argv", ["migration", "preview", str(a), str(b)])
    assert migration.main() == 0
    assert "b v1" in capsys.readouterr().out
    assert migration.main() == 0
    first, second = output.glob("naiwa-preview*.json")
    assert first.read_bytes() == second.read_bytes()
    assert json.loads(first.read_bytes())["rows"][0]["suggestion"] == "reuse"
    with pytest.raises(ValueError, match="相同"):
        compare(migration.load(a), migration.load(a))
    for bad in ({"version": 2}, {"version": True}, {"source": "../test"}, {"format": "naiwa.backup"},
                {"secret": 1}, {"items": tiny("b").model_dump()["items"] * 2}):
        b.write_text(json.dumps({**tiny("b").model_dump(), **bad}))
        assert migration.main() == 1
    b.write_text('{"version":2,"version":1}')
    with pytest.raises(ValueError, match="重复"):
        migration.load(b)
    assert len(list(output.iterdir())) == 4


def test_replaced_original_without_restore_record(tmp_path):
    old, new = sample((34, 20)), sample((57, 20))
    with store(tmp_path) as engine:
        ingest(old, Metadata(), tmp_path, engine)
        before = migration.export(engine, tmp_path, "first")
        with Session(engine) as db, db.begin():
            row = db.get_one(ArchiveItem, 1)
            row.media_version = "a" * 32
            row.sha256 = sha256(new).hexdigest()
            row.file_size, row.width = len(new), 57
            (tmp_path / row.media_key("original")).write_bytes(new)
        after = migration.export(engine, tmp_path, "second")
    assert after.items[0].previous == [sha256(old).hexdigest()]
    for a, b in ((before, after), (after, before)):
        result = compare(a, b)["rows"][0]
        assert result["flags"] == ["history", "id_collision", "review"]
        assert result["related"][0]["id"] == 1


def test_merge_target_also_needs_review():
    a, b = tiny("left"), tiny("right")
    a.items.append(a.items[0].model_copy(update=dict(
        id=2, state="merged", merged_into=1, sha256="3" * 64)))
    assert compare(a, b)["rows"][0]["flags"] == ["history", "identical", "review"]
