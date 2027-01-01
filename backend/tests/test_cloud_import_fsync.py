"""An ENOSPC on the last preview must leave the image available for a clean retry."""
import errno
import json
import os

import pytest

from app.services.ingest import Metadata, ingest
from tests.cloud_support.gallery import local_postgres as local_postgres, project as project
from scripts import migration_batch as batch, migration_import as importer
from scripts.backup_bundle import checksum
from tests.test_cloud_batch_overlap import (
    digest, export, import_package, library, visible, workspace as workspace,
)
from tests.test_ingest import sample
from tests.test_migration import snapshot


def test_retry_after_preview_sync_failure(workspace, monkeypatch):
    original, waiting, old = sample((800, 400)), sample((20, 10)), sample((710, 370))
    package = export(workspace, "retry", {"月色": original}, [waiting])
    token = checksum(package)
    target = workspace / "target"
    media, inbox = target / "media", target / "inbox"
    target.mkdir()
    with library(workspace / "db") as engine:
        existing = ingest(old, Metadata(name="原有"), media, engine)
        assert existing.status == "imported"
        before = snapshot(media, engine)
        fsync = os.fsync
        full = OSError(errno.ENOSPC, "simulated full disk")

        def fail_preview(fd):
            # Match the open file, without guessing the next database ID or relying on /proc.
            opened = os.fstat(fd)
            for path in (media / "640").glob("*.png"):
                if os.path.samestat(path.stat(), opened):
                    assert (media / "original" / path.name).read_bytes() == original
                    assert (media / "320" / path.name).stat().st_size > 0
                    assert opened.st_size > 0
                    raise full
            fsync(fd)

        with monkeypatch.context() as patch, pytest.raises(OSError) as error:
            patch.setattr(os, "fsync", fail_preview)
            importer.run(package, target, engine, confirm=token)
        assert error.value is full
        assert snapshot(media, engine) == before
        assert not list(inbox.glob("*.png"))
        folder, = (target / "reports").iterdir()
        assert not (folder / "result.json").exists()
        assert not (target / ".migration-receipts" / (folder.name + ".json")).exists()
        journal = folder / "progress.jsonl"
        started = json.loads(journal.read_bytes())
        assert started["status"] == "applying" and started["sha256"] == digest(original)

        report, items = import_package(package, target, engine, {
            digest(original): "imported", digest(waiting): "queued",
        })
        assert checksum(package) == token and report.parent != folder
        assert json.loads(journal.read_bytes()) == started
        imported = items[digest(original)]["targetId"]
        assert visible(engine) == {digest(old): existing.id, digest(original): imported}
        assert (media / "original" / f"{imported}.png").read_bytes() == original
        queued = inbox / f"{digest(waiting)}.png"
        assert queued.read_bytes() == waiting
        verified = batch.run(package, report, target, engine)
        assert verified["trustedBatch"] and verified["counts"] == {"verified": 2}
        restored = snapshot(media, engine)
        assert before[1].items() <= restored[1].items()
        assert len(restored[1]) == len(before[1]) + 3

        replay, _ = import_package(package, target, engine, {
            digest(original): "duplicate", digest(waiting): "waiting",
        })
        assert batch.run(package, replay, target, engine)["counts"] == {"skipped": 2}
        assert snapshot(media, engine) == restored
        assert list(inbox.glob("*.png")) == [queued]
        assert batch.run(package, report, target, engine) == verified
