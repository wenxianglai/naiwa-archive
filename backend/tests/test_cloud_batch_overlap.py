"""Rolling back a later import must preserve the first batch's shared files."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import database_url
from app.models import ArchiveItem
from app.services.ingest import Metadata, ingest
from tests.cloud_support.gallery import local_postgres as local_postgres, project as project
from scripts import migration_batch as batch, migration_import as importer
from scripts.backup_bundle import checksum
from scripts.migration_package import package
from scripts.migration_validation import REVISION
from tests.stores import store
from tests.test_ingest import sample
from tests.test_migration import snapshot


@pytest.fixture
def workspace(project, request, monkeypatch):
    monkeypatch.setenv("HOME", str(project))
    if os.getenv("NAIWA_TEST_POSTGRES") != "1":
        return project
    # Keep project's private password file and let local_postgres supply the entire URL.
    for key in tuple(os.environ):
        if key.startswith(("PG", "NAIWA_")) and key not in ("PGPASSFILE", "NAIWA_TEST_POSTGRES"):
            monkeypatch.delenv(key)
    server = request.getfixturevalue("local_postgres")
    try:
        if server.url != database_url() or not Path(server.url.host or "").is_absolute():
            raise RuntimeError("Expected the private PostgreSQL socket")
        with server.connect() as conn:
            local, directory, user, name = conn.exec_driver_sql(
                "SELECT inet_server_addr() IS NULL AND current_setting('listen_addresses') = '', "
                "current_setting('data_directory'), current_user, current_database()"
            ).one()
        if not local or Path(directory).resolve() != project / "cluster" or (user, name) != ("drill", "postgres"):
            raise RuntimeError("Expected the fixture's cluster, role and database")
    finally:
        server.dispose()
    return project


@contextmanager
def library(root):
    with store(root) as engine:
        if engine.dialect.name == "sqlite":
            with engine.begin() as conn:
                conn.exec_driver_sql("CREATE TABLE alembic_version (version_num text)")
                conn.exec_driver_sql("INSERT INTO alembic_version VALUES (?)", (REVISION,))
        yield engine


def export(root, source, photos, waiting):
    queue = root / source / "inbox"
    queue.mkdir(parents=True)
    for index, raw in enumerate(waiting):
        (queue / f"{index}.png").write_bytes(raw)
    media = root / source / "media"
    with library(root / source / "db") as engine:
        for name, raw in photos.items():
            metadata = Metadata(name=name, tag=["月亮", "晚安"], series="夜色")
            assert ingest(raw, metadata, media, engine).status == "imported"
        path, _ = package(engine, media, source, root / "exports", queue=queue)
        return path


def digest(raw):
    return sha256(raw).hexdigest()


def import_package(path, target, engine, expected):
    before = snapshot(target, engine)
    preview = importer.run(path, target, engine)
    assert snapshot(target, engine) == before
    assert preview["packageSha256"] == checksum(path)
    planned = {"imported": "publish", "queued": "queue"}
    assert {i["sha256"]: i["status"] for i in preview["items"]} == {
        key: planned.get(status, status) for key, status in expected.items()
    }
    result = importer.run(path, target, engine, confirm=preview["packageSha256"])
    report = Path(result["reportDirectory"]) / "result.json"
    assert json.loads(report.read_bytes()) == result
    items = {i["sha256"]: i for i in result["items"]}
    assert {key: item["status"] for key, item in items.items()} == expected
    receipt = target / ".migration-receipts" / (report.parent.name + ".json")
    evidence = json.loads(receipt.read_bytes())
    assert evidence["files"]["result.json"] == checksum(report)
    assert {key: stamp[0] for key, stamp in evidence["published"].items()} == {
        key: items[key]["targetId"] for key, status in expected.items() if status == "imported"
    }
    assert {key: stamp[0] for key, stamp in evidence["queued"].items()} == {
        key: f"{key}.png" for key, status in expected.items() if status == "queued"
    }
    return report, items


def visible(engine):
    with Session(engine) as db:
        return {row.sha256: row.id for row in db.scalars(select(ArchiveItem).where(ArchiveItem.visible()))}


def test_rollback_only_owns_new_items(workspace):
    shared, a, b = (sample((720, h)) for h in (125, 230, 315))
    waiting, qa, qb = (sample((42, h)) for h in (11, 12, 13))
    # Reverse the source IDs so that using B's local ID would withdraw A's shared picture.
    first = export(workspace, "a", {"shared": shared, "a": a}, [waiting, qa])
    second = export(workspace, "b", {"b": b, "shared": shared}, [qb, waiting])
    target = workspace / "target"
    target.mkdir()
    with library(workspace / "db") as engine:
        report_a, items_a = import_package(first, target, engine, {
            digest(shared): "imported", digest(a): "imported", digest(waiting): "queued", digest(qa): "queued",
        })
        ids = {key: items_a[key]["targetId"] for key in (digest(shared), digest(a))}
        assert visible(engine) == ids
        verified_a = batch.run(first, report_a, target, engine)
        assert verified_a["trustedBatch"] and verified_a["counts"] == {"verified": 4}
        _, files_a = snapshot(target, engine)
        for key in ids.values():
            for size in ("original", "320", "640"):
                assert target / "media" / size / f"{key}.png" in files_a

        report_b, items_b = import_package(second, target, engine, {
            digest(shared): "duplicate", digest(b): "imported", digest(waiting): "waiting", digest(qb): "queued",
        })
        assert items_b[digest(shared)]["targetId"] == ids[digest(shared)]
        assert items_b[digest(waiting)]["targetId"] is None
        assert items_b[digest(b)]["sourceId"] == ids[digest(shared)]
        added = items_b[digest(b)]["targetId"]
        assert visible(engine) == {**ids, digest(b): added}
        queued = target / "inbox" / f"{digest(qb)}.png"
        assert {p.name: p.read_bytes() for p in queued.parent.glob("*.png")} == {
            f"{digest(raw)}.png": raw for raw in (waiting, qa, qb)
        }

        before = snapshot(target, engine)
        assert files_a.items() <= before[1].items()
        with pytest.raises(ValueError, match="ZIP"):
            batch.run(second, report_a, target, engine, rollback=True)
        assert snapshot(target, engine) == before
        args = second, report_b, target, engine
        preview = batch.run(*args, rollback=True)
        assert snapshot(target, engine) == before
        assert preview["trustedBatch"] and preview["ok"]
        assert preview["withdrawIds"] == [added] and preview["quarantine"] == [queued.name]
        token = preview["reportSha256"]
        assert token == checksum(report_b) and preview["packageSha256"] == checksum(second)
        result = batch.run(*args, rollback=True, confirm=token)
        assert result["withdrawIds"] == [added] and result["quarantine"] == [queued.name]
        assert {i["sha256"]: i["verification"] for i in result["items"]} == {
            digest(shared): "skipped", digest(waiting): "skipped", digest(b): "rolled_back", digest(qb): "rolled_back",
        }
        backup = report_b.parent / "rollback"
        assert json.loads((backup / "completed.json").read_bytes()) == result
        assert checksum(backup / "package.zip") == checksum(second)
        assert checksum(backup / "result.json") == token
        assert visible(engine) == ids
        with Session(engine) as db:
            assert db.get_one(ArchiveItem, added).deleted_at is not None
        assert batch.run(first, report_a, target, engine) == verified_a
        after = snapshot(target, engine)
        # The only file move is B's waiting image, with bytes and mtime preserved.
        expected = before[1].copy()
        expected[backup / queued.name] = expected.pop(queued)
        actual = after[1].copy()
        for name in ("package.zip", "result.json", "intent.json", "completed.json"):
            actual.pop(backup / name)
        assert actual == expected

        replay = batch.run(*args, rollback=True, confirm=token)
        assert replay["ok"] and replay["counts"] == {"rolled_back": 2, "skipped": 2}
        assert replay["withdrawIds"] == [] and replay["quarantine"] == []
        assert snapshot(target, engine) == after
