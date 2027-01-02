import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from deploy.cloud.admin import avatar_transfer


def test_failed_collection_supersedes_last_complete_backup(tmp_path, monkeypatch):
    for name in ("NAIWA_BACKUP_HOME", "NAIWA_STORAGE", "NAIWA_PG_BIN"):
        monkeypatch.setenv(name, str(tmp_path))
    from deploy.cloud.admin import cloud_backup as b

    monkeypatch.setattr(b, "WORK", tmp_path)
    monkeypatch.setattr(b, "LOG", tmp_path / "events.jsonl")
    b.record("backup_complete")
    with (
        patch.object(b, "collect", side_effect=RuntimeError("unavailable")),
        pytest.raises(RuntimeError, match="unavailable"),
    ):
        b.backup(["test"])
    assert [json.loads(line)["event"] for line in b.LOG.read_text().splitlines()] == [
        "backup_complete", "collection_start",
    ]


@pytest.mark.parametrize("missing", [False, True])
def test_collect_checks_original_and_selects_snapshot_tag(tmp_path, monkeypatch, missing):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "backend"))
    for name in ("NAIWA_BACKUP_HOME", "NAIWA_STORAGE", "NAIWA_PG_BIN"):
        monkeypatch.setenv(name, str(tmp_path))
    from deploy.cloud.admin import cloud_backup as b

    monkeypatch.setitem(sys.modules, "avatar_transfer", avatar_transfer)
    monkeypatch.setattr(b, "WORK", tmp_path)
    monkeypatch.setattr(b, "MEDIA", tmp_path / "original")
    monkeypatch.setattr(b, "LOG", tmp_path / "events.jsonl")
    b.MEDIA.mkdir()
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox/test.png").write_bytes(b"pending")
    (b.MEDIA / "42.png").write_bytes(b"example")
    avatar = "user_avatars/1-" + "a" * 32 + ".png"

    def fake(stage):
        (stage / "archive.dump").write_bytes(b"snapshot")
        return {"public.memes": 1}, [(42, None, "png", hashlib.sha256(b"example").hexdigest())], [avatar], []

    def fetch(name):
        if missing and name == avatar:
            raise RuntimeError("avatar unavailable")
        return b"\x89PNG\r\n\x1a\nfixture"

    def save(repo, stage, tag):
        manifest = json.loads((stage / "manifest.json").read_text())
        assert manifest["missing_avatars"] == ([avatar] if missing else [])
        assert len(manifest["hashes"]) == (3 if missing else 4)
        for name, digest in manifest["hashes"].items():
            assert b.sha(stage / name) == digest
        assert (stage / "inbox/test.png").read_bytes() == b"pending"
        assert tag == ("naiwa-partial" if missing else "naiwa-pending")

    with (
        patch.object(b, "database", fake),
        patch.object(avatar_transfer, "fetch", fetch),
        patch.object(b, "save_snapshot", save),
    ):
        if missing:
            with pytest.raises(RuntimeError, match="avatars missing"):
                b.backup(["test"])
        else:
            b.backup(["test"])
        (b.MEDIA / "42.png").write_bytes(b"damaged")
        with pytest.raises(RuntimeError, match="source hash mismatch"):
            b.backup(["test"])


@pytest.mark.parametrize("failure", ["check", "manifest", "dump", "pg_restore", "tag", None])
def test_only_publish_the_snapshot_that_passed_restore(tmp_path, monkeypatch, failure):
    for name in ("NAIWA_BACKUP_HOME", "NAIWA_STORAGE", "NAIWA_PG_BIN"):
        monkeypatch.setenv(name, str(tmp_path))
    from deploy.cloud.admin import cloud_backup as b

    monkeypatch.setattr(b, "WORK", tmp_path)
    monkeypatch.setattr(b, "LOG", tmp_path / "events.jsonl")
    ident, published = "a" * 64, "b" * 64
    dump = b"archive"
    manifest = json.dumps({"hashes": {"archive.dump": hashlib.sha256(dump).hexdigest()}})
    tags = set()
    restored = []

    def collect(stage):
        (stage / "manifest.json").write_text(manifest)
        return []

    def restic(repo, command, *args, cwd=None):
        if command == "backup":
            tags.update(args[args.index("--tag") + 1].split(","))
            return json.dumps({"snapshot_id": ident, "total_files_processed": 2})
        if command == "check":
            if failure == "check":
                raise RuntimeError("check failed")
            return
        if command == "restore":
            assert args[0] == ident
            dest = Path(args[args.index("--target") + 1])
            (dest / "archive.dump").write_bytes(b"bad" if failure == "dump" else dump)
            (dest / "manifest.json").write_text(manifest + (" " if failure == "manifest" else ""))
            return
        assert command == "tag" and ident in args
        if failure == "tag":
            return '{"message_type":"summary","changed_snapshots":0}'
        tags.clear()
        tags.update(args[args.index("--set") + 1].split(","))
        return (
            "create exclusive lock for repository\n"
            + json.dumps({"message_type": "changed", "old_snapshot_id": ident, "new_snapshot_id": published})
            + '\n{"message_type":"summary","changed_snapshots":1}'
        )

    def pg_restore(args):
        assert Path(args[0]).name == "pg_restore"
        if failure == "pg_restore":
            raise RuntimeError("invalid dump")
        restored.append(Path(args[-1]).read_bytes())

    with (
        patch.object(b, "collect", collect),
        patch.object(b, "restic", restic),
        patch.object(b, "run", pg_restore),
    ):
        if failure:
            with pytest.raises(RuntimeError):
                b.backup(["test"])
            assert tags == {"naiwa-pending"}
            assert "backup_complete" not in b.LOG.read_text()
        else:
            b.backup(["test"])
            assert restored == [dump]
            assert tags == {"naiwa-production", "naiwa-verified"}
            assert published in b.LOG.read_text()


@pytest.mark.skipif(not shutil.which("pwsh"), reason="需要 PowerShell 7")
@pytest.mark.parametrize("scenario", ["verified", "legacy", "unrelated"])
def test_mirror_only_copies_verified_snapshot(tmp_path, scenario):
    mirror = Path(__file__).parents[1] / "mirror.ps1"
    (tmp_path / "config").touch()
    fake = tmp_path / "fake.py"
    fake.write_text("""
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
scenario = os.environ["SCENARIO"]
if "copy" in args:
    Path("copied").write_text(args[1])
elif "--repo" in args:
    if "naiwa-verified" not in args[args.index("--tag") + 1].split(","):
        rows = [{"id": "c" * 64}]
    elif scenario == "legacy":
        rows = []
    else:
        rows = [{"id": "b" * 64, "original": "a" * 64}]
    print(json.dumps([{"snapshots": rows}] if rows else []))
else:
    original = "d" if scenario == "unrelated" else "a"
    print(json.dumps([{"id": "e" * 64, "original": original * 64}]))
""")
    if os.name == "nt":
        (tmp_path / "restic.cmd").write_text(f'@"{sys.executable}" fake.py %*\n')
    else:
        script = tmp_path / "restic"
        script.write_text(f'#!/bin/sh\nexec "{sys.executable}" fake.py "$@"\n')
        script.chmod(0o700)
    result = subprocess.run(
        [shutil.which("pwsh"), "-NoProfile", "-File", str(mirror)],
        cwd=tmp_path,
        check=False,
        env={
            **{k: os.environ[k] for k in ("SystemRoot", "PATHEXT", "ComSpec") if k in os.environ},
            "PATH": str(tmp_path),
            "SCENARIO": scenario,
            "RESTIC_REPOSITORY": str(tmp_path),
            "RESTIC_FROM_REPOSITORY": "s3:https://example.invalid",
            "RESTIC_PASSWORD": "local",
            "RESTIC_FROM_PASSWORD": "remote",
            "AWS_ACCESS_KEY_ID": "fake",
            "AWS_SECRET_ACCESS_KEY": "fake",
        },
        capture_output=True,
        timeout=20,
    )
    copied = tmp_path / "copied"
    if scenario == "legacy":
        assert not copied.exists()
    else:
        assert copied.read_text() == "b" * 64
    assert (result.returncode == 0) == (scenario == "verified"), result.stderr


def test_collect_retains_replaced_gif_active_merge_and_restore_sources(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "backend"))
    for name in ("NAIWA_BACKUP_HOME", "NAIWA_STORAGE", "NAIWA_PG_BIN"):
        monkeypatch.setenv(name, str(tmp_path))
    from deploy.cloud.admin import cloud_backup as b
    from tests.gif_samples import gif_bytes
    from tests.test_ingest import sample

    monkeypatch.setitem(sys.modules, "avatar_transfer", avatar_transfer)
    monkeypatch.setattr(avatar_transfer, "fetch", lambda name: None)
    monkeypatch.setattr(b, "MEDIA", tmp_path / "original")
    monkeypatch.setattr(b, "LOG", tmp_path / "test.log")
    b.MEDIA.mkdir()
    rejected = tmp_path / "inbox/退回/不合适"
    rejected.mkdir(parents=True)
    version, older = "a" * 32, "b" * 32
    pending = gif_bytes(marker=6)
    marker = hashlib.sha256(pending).hexdigest()
    files = {
        "original/1.gif": gif_bytes(),
        f"original/1-{version}.png": sample(),
        f"original/2-{older}.gif": gif_bytes(frames=3),
        "original/3.jpg": sample((55, 40), "RGB", "JPEG"),
        f"original/3-{older}.png": sample((33, 20)),
        "inbox/退回/不合适/retired.GIF": pending,
        "inbox/waiting.gif": gif_bytes(marker=4),
        ".inbox-seeded": marker.encode(),
    }
    for key, data in files.items():
        (tmp_path / key).write_bytes(data)
    (b.MEDIA / "999.gif").write_bytes(gif_bytes(marker=12))
    items = [(1, version, "png", b.sha(b.MEDIA / f"1-{version}.png")),
             (2, older, "gif", b.sha(b.MEDIA / f"2-{older}.gif")),
             (3, None, "jpg", b.sha(b.MEDIA / "3.jpg"))]
    history = [(3, b.sha(b.MEDIA / f"3-{older}.png"))]
    monkeypatch.setattr(b, "database", lambda stage: ({}, items, [], history))
    stage = tmp_path / "stage"
    stage.mkdir()
    assert b.collect(stage) == []
    manifest = json.loads((stage / "manifest.json").read_text())
    assert manifest["hashes"] == {k: hashlib.sha256(raw).hexdigest() for k, raw in files.items()}
    for key, data in files.items():
        assert (stage / key).read_bytes() == data
    (b.MEDIA / f"3-{older}.png").unlink()
    broken = tmp_path / "broken"
    broken.mkdir()
    with pytest.raises(RuntimeError, match="missing restore source"):
        b.collect(broken)
