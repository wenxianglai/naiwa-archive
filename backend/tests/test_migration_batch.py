"""Exercise the CLI's verification and rollback paths with mixed C1 batches."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ArchiveItem, Comment, User
from app.services.ingest import Metadata, ingest
from scripts import migration_batch as batch
from scripts.backup_bundle import checksum
from scripts.migration_package import package
from tests.test_ingest import sample
from tests.test_migration import snapshot
from tests.test_migration_import import admin_client, apply, libraries as libraries, replace_original


@pytest.fixture()
def mixed(libraries, tmp_path):
    source, left, target, right = libraries
    ingest(sample((30, 20)), Metadata(name="来自本地"), source, left)
    ingest(sample((30, 20)), Metadata(name="原有"), target / "media", right)
    ingest(sample((900, 500)), Metadata(name="导入", tag=["艺术", "经典"], series="系列"), source, left)
    queue = tmp_path / "queue"
    queue.mkdir()
    for i in (1, 2):
        (queue / f"{i}.png").write_bytes(sample((50, i)))
    path, _ = package(left, source, "mac", tmp_path / "export", queue=queue)
    result = apply(path, target, right)
    assert result["counts"] == {"conflict": 1, "imported": 1, "queued": 2}
    report = Path(result["reportDirectory"]) / "result.json"
    return path, report, target, right


def test_batch_preview_confirm_and_replay(mixed):
    path, report, target, right = mixed
    before = snapshot(target, right)
    verified = batch.run(*mixed)
    assert verified["counts"] == {"verified": 3, "skipped": 1}
    preview = batch.run(*mixed, rollback=True)
    assert preview["withdrawIds"] == [2] and len(preview["quarantine"]) == 2
    with pytest.raises(ValueError):
        batch.run(*mixed, rollback=True, confirm=checksum(path))
    assert snapshot(target, right) == before
    token = preview["reportSha256"]
    result = batch.run(*mixed, rollback=True, confirm=token)
    assert result["counts"] == {"rolled_back": 3, "skipped": 1}
    backup = Path(result["backupDirectory"])
    assert checksum(backup / "package.zip") == checksum(path)
    assert checksum(backup / "result.json") == checksum(report)
    assert len(list(backup.glob("*.png"))) == 2
    assert not list((target / "inbox").glob("*.png"))
    assert (target / "media/original/2.png").exists()
    with Session(right) as db:
        assert db.get_one(ArchiveItem, 2).deleted_at is not None
        assert db.get_one(ArchiveItem, 1).name == "原有"
        assert list(db.scalars(select(ArchiveItem.id).where(ArchiveItem.visible()))) == [1]
    before = snapshot(target, right)
    assert batch.run(*mixed)["counts"] == {"rolled_back": 3, "skipped": 1}
    assert batch.run(*mixed, rollback=True, confirm=token)["withdrawIds"] == []
    assert snapshot(target, right) == before


@pytest.mark.parametrize("change", ["likes", "name", "comments", "original", "preview_320",
                                     "preview_640", "inbox_digest", "inbox_replaced", "already_reviewed"])
def test_changed_item_blocks_whole_batch(mixed, change):
    _, report, target, right = mixed
    token = batch.run(*mixed, rollback=True)["reportSha256"]
    waiting = next((target / "inbox").glob("*.png"))
    if change == "inbox_digest":
        waiting.write_bytes(b"corrupt")
    elif change == "inbox_replaced":
        replacement = target / "new.png"
        replacement.write_bytes(waiting.read_bytes())
        replacement.replace(waiting)
    elif change == "already_reviewed":
        ingest(waiting.read_bytes(), Metadata(), target / "media", right)
    elif change.startswith("preview_") or change == "original":
        (target / "media" / change.removeprefix("preview_") / "2.png").write_bytes(b"corrupt")
    else:
        with Session(right) as db, db.begin():
            if change == "comments":
                user = User(username="test", password_hash="fixture")
                db.add(user)
                db.flush()
                db.add(Comment(meme_id=2, user_id=user.id, text="留言", status="pending"))
            else:
                setattr(db.get_one(ArchiveItem, 2), change, 1 if change == "likes" else "新名称")
    before = snapshot(target, right)
    result = batch.run(*mixed, rollback=True, confirm=token)
    assert not result["ok"] and any(change in e["issues"] for e in result["items"])
    assert snapshot(target, right) == before and not (report.parent / "rollback").exists()


@pytest.mark.parametrize("file", ["result.json", "progress.jsonl", "plan.json"])
def test_changed_report_is_not_authority(mixed, file):
    _, report, target, right = mixed
    changed = report.parent / file
    changed.write_bytes(changed.read_bytes() + b" ")
    before = snapshot(target, right)
    with pytest.raises(ValueError, match="已改变"):
        batch.run(*mixed, rollback=True, confirm=checksum(report))
    assert snapshot(target, right) == before


@pytest.mark.parametrize("missing", [False, True])
def test_approved_then_replaced_inbox_item_blocks_whole_rollback(mixed, missing):
    _, report, target, right = mixed
    waiting = next((target / "inbox").glob("*.png"))
    digest = checksum(waiting)
    with admin_client(target, right) as client:
        key = client.post(f"/inbox/{digest}/accept", json={}).raise_for_status().json()["id"]
        replace_original(client, key, digest)
    if missing:
        (target / f"media/original/{key}.png").unlink()
    before = snapshot(target, right)
    for options in ({}, {"rollback": True}, {"rollback": True, "confirm": checksum(report)}):
        result = batch.run(*mixed, **options)
        record = next(item for item in result["items"] if item["sha256"] == digest)
        assert not result["ok"]
        assert ("incomplete_history" if missing else "already_reviewed") in record["issues"]
    assert snapshot(target, right) == before


def test_old_report_cannot_rollback(mixed):
    _, report, target, right = mixed
    (target / ".migration-receipts" / (report.parent.name + ".json")).unlink()
    before = snapshot(target, right)
    assert batch.run(*mixed)["trustedBatch"] is False
    with pytest.raises(ValueError, match="只能进行只读验证"):
        batch.run(*mixed, rollback=True, confirm=checksum(report))
    assert snapshot(target, right) == before


@pytest.mark.parametrize("change", ["unknown", "wrong_kind", "missing_id", "negative_id", "spurious_id",
                                     "missing_progress", "skipped_import"])
def test_legacy_report_rejects_inconsistent_results(mixed, change):
    _, report, target, right = mixed
    (target / ".migration-receipts" / (report.parent.name + ".json")).unlink()
    data = json.loads(report.read_bytes())
    imported, queued = data["items"][1:3]
    if change == "unknown":
        imported["status"] = "importd"
    elif change == "wrong_kind":
        queued.update(status="imported", targetId=2)
    elif change == "missing_id":
        data["items"][0]["targetId"] = None
    elif change == "negative_id":
        imported["targetId"] = -1
    elif change == "spurious_id":
        queued.update(status="waiting", targetId=1)
    elif change == "missing_progress":
        (report.parent / "progress.jsonl").unlink()
    else:
        imported["status"] = "duplicate"
    data["counts"] = dict(Counter(r["status"] for r in data["items"]))
    report.write_text(json.dumps(data), encoding="utf-8")
    before = snapshot(target, right)
    with pytest.raises(ValueError):
        batch.run(*mixed)
    assert before == snapshot(target, right)


def test_legacy_drafts_must_match_queued_items(libraries, tmp_path):
    source, left, target, right = libraries
    queue = tmp_path / "queue"
    queue.mkdir()
    image = queue / "draft.png"
    image.write_bytes(sample())
    drafts = tmp_path / "drafts.json"
    record = dict(digest=checksum(image), tag=["second", "first"], series=None)
    drafts.write_text(json.dumps(dict(format="naiwa.drafts", version=1, exportedAt="2026-01-01T00:00:00Z",
                                      records=[record])), encoding="utf-8")
    package_path, _ = package(left, source, "local", tmp_path / "out", queue=queue, drafts=drafts)
    folder = Path(apply(package_path, target, right)["reportDirectory"])
    (target / ".migration-receipts" / (folder.name + ".json")).unlink()
    args = (package_path, folder / "result.json", target, right)
    assert batch.run(*args)["counts"] == {"verified": 1}
    (folder / "drafts.json").unlink()
    with pytest.raises(ValueError, match="草稿"):
        batch.run(*args)


def test_backup_failure_does_not_withdraw(mixed, monkeypatch):
    _, report, target, right = mixed
    monkeypatch.setattr(batch, "copy_source", lambda *a: "bad")
    with pytest.raises(ValueError, match="备份"):
        batch.run(*mixed, rollback=True, confirm=checksum(report))
    assert not (report.parent / "rollback").exists()
    assert len(list((target / "inbox").glob("*.png"))) == 2
    with Session(right) as db:
        assert db.get_one(ArchiveItem, 2).deleted_at is None


def test_retry_interrupted_inbox_transfer(mixed, monkeypatch):
    _, report, target, right = mixed
    original = batch.quarantine

    def interrupt(source, destination):
        original(source, destination)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(batch, "quarantine", interrupt)
        with pytest.raises(KeyboardInterrupt):
            batch.run(*mixed, rollback=True, confirm=checksum(report))
    with Session(right) as db:
        assert db.get_one(ArchiveItem, 2).deleted_at is None
    assert len(list((target / "inbox").glob("*.png"))) == 1
    result = batch.run(*mixed, rollback=True, confirm=checksum(report))
    assert result["ok"] and result["withdrawIds"] == [2]
    assert batch.run(*mixed)["counts"] == {"rolled_back": 3, "skipped": 1}


def test_interrupted_after_rollback_commit(mixed, monkeypatch):
    _, report, _, _ = mixed
    token = checksum(report)
    save = batch.save

    def stop(path, data):
        if path.name == "completed.json":
            raise KeyboardInterrupt
        save(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(batch, "save", stop)
        with pytest.raises(KeyboardInterrupt):
            batch.run(*mixed, rollback=True, confirm=token)
    retried = batch.run(*mixed, rollback=True, confirm=token)
    assert retried["counts"] == {"rolled_back": 3, "skipped": 1}
    assert not retried["withdrawIds"] and not retried["quarantine"]
    assert (report.parent / "rollback/completed.json").is_file()


@pytest.mark.parametrize("after_commit", [False, True])
def test_retry_protects_restored_inbox_even_without_completion_record(mixed, monkeypatch, after_commit):
    _, report, target, right = mixed
    token = checksum(report)
    save = batch.save
    move = batch.quarantine

    def stop_after_commit(path, data):
        if path.name == "completed.json":
            raise KeyboardInterrupt
        save(path, data)

    def stop_after_move(source, destination):
        move(source, destination)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        if after_commit:
            patch.setattr(batch, "save", stop_after_commit)
        else:
            patch.setattr(batch, "quarantine", stop_after_move)
        with pytest.raises(KeyboardInterrupt):
            batch.run(*mixed, rollback=True, confirm=token)
    folder = report.parent / "rollback"
    assert not (folder / "completed.json").exists()
    moved = next(folder.glob("*.png"))
    # A rename back preserves the original inode, mtime and digest.
    moved.rename(target / "inbox" / moved.name)
    before = snapshot(target, right)
    for confirm in (None, token):
        result = batch.run(*mixed, rollback=True, confirm=confirm)
        assert not result["ok"]
        assert any("changed_after_rollback" in e["issues"] for e in result["items"])
    assert snapshot(target, right) == before


@pytest.mark.parametrize("recorded", [False, True])
def test_retry_link_before_unlink(mixed, monkeypatch, recorded):
    _, report, target, _ = mixed
    token = checksum(report)

    save = batch.save

    def interrupt_journal(path, data):
        if path.parent.name != "moves" or recorded:
            save(path, data)
        if path.parent.name == "moves":
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(batch, "save", interrupt_journal)
        with pytest.raises(KeyboardInterrupt):
            batch.run(*mixed, rollback=True, confirm=token)
    assert len(list((target / "inbox").glob("*.png"))) == 2
    assert batch.run(*mixed, rollback=True, confirm=token)["counts"] == {"rolled_back": 3, "skipped": 1}
    assert not list((target / "inbox").glob("*.png"))


def test_receipt_times_compare_instants_across_sessions(mixed):
    _, report, target, right = mixed
    receipt = target / ".migration-receipts" / (report.parent.name + ".json")
    evidence = json.loads(receipt.read_bytes())
    stamp, = evidence["published"].values()
    if right.dialect.name == "postgresql":
        with right.begin() as db:
            db.exec_driver_sql("SET TIME ZONE 'Asia/Shanghai'")
    else:
        # Older receipts may have a local offset or a naive UTC timestamp.
        for i in (1, 2):
            instant = datetime.fromisoformat(stamp[i]).replace(tzinfo=timezone.utc)
            stamp[i] = instant.astimezone(timezone(timedelta(hours=8))).isoformat()
        receipt.write_text(json.dumps(evidence), encoding="utf-8")
    assert batch.run(*mixed)["ok"]
    assert batch.run(*mixed, rollback=True, confirm=checksum(report))["ok"]
    assert batch.run(*mixed)["counts"] == {"rolled_back": 3, "skipped": 1}
    stamp[1] = (datetime.fromisoformat(stamp[1]) + timedelta(seconds=1)).isoformat()
    receipt.write_text(json.dumps(evidence), encoding="utf-8")
    assert "row_changed" in batch.run(*mixed)["items"][1]["issues"]


def test_rollback_never_repeats_after_manual_restore(mixed):
    _, report, target, right = mixed
    token = checksum(report)
    batch.run(*mixed, rollback=True, confirm=token)
    with Session(right) as db, db.begin():
        db.get_one(ArchiveItem, 2).deleted_at = None
    before = snapshot(target, right)
    result = batch.run(*mixed, rollback=True, confirm=token)
    assert not result["ok"] and "changed_after_rollback" in result["items"][1]["issues"]
    assert before == snapshot(target, right)
