"""These tests only back up temporary files, never the developer's database or inbox."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import URL

from scripts import backup, backup_bundle as bundle


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "PROJECT", tmp_path)
    monkeypatch.setattr(backup, "database_url", lambda: pytest.fail("unexpected connection"))
    inbox = tmp_path / "inbox"
    (inbox / "退回/重复").mkdir(parents=True)
    (inbox / "退回/重复/同名.jpg").write_bytes(b"original")
    (inbox / "同名.jpg").write_bytes(b"original")
    (inbox / ".sources").mkdir()
    (inbox / ".sources/x.json").write_bytes(b"{}")
    (inbox / ".model.jsonl").write_bytes(b"{}")
    for name in (".env", ".env.local", ".similar.db", ".similar.db-wal", "model.pt"):
        (inbox / name).write_bytes(b"excluded")
    return tmp_path


def draft_file(project):
    draft = project / "草稿 文件.json"
    bundle.write_json(draft, {
        "format": "naiwa.drafts", "version": 1, "exportedAt": datetime.now(timezone.utc).isoformat(),
        "records": [{"digest": "a" * 64, "tag": [], "series": None},
                    {"digest": "b" * 64, "tag": ["经典"], "series": "大笑", "name": None, "editedAt": 123}],
    })
    return draft


def save(project, *, preview=False, drafts=None, output=None):
    return backup.snapshot(preview=preview, inbox_only=True, output=output or project / "备份", drafts=drafts)


def test_preview_no_writes_and_no_database(project, capsys):
    assert save(project, preview=True) is None
    assert not (project / "备份").exists()
    assert not (project / "inbox/.review.lock").exists()
    assert "未包含浏览器草稿" in capsys.readouterr().out


def test_inbox_includes_rejected_and_unchanged_drafts(project):
    drafts = draft_file(project)
    result = save(project, drafts=drafts)
    assert (result / bundle.DRAFTS).read_bytes() == drafts.read_bytes()
    assert (result / "inbox/退回/重复/同名.jpg").read_bytes() == b"original"
    assert (result / "inbox/同名.jpg").read_bytes() == b"original"
    assert {p.name for p in (result / "inbox").iterdir()} == {"退回", "同名.jpg", ".sources", ".model.jsonl"}
    assert (result / "inbox/.sources/x.json").is_file()
    manifest = json.loads((result / "manifest.json").read_bytes())
    assert manifest["drafts"]["records"] == 2
    assert manifest["kind"] == "inbox" and manifest["revision"] is None
    assert not (result / bundle.DUMP).exists()
    with patch("scripts.backup.subprocess.run") as command:
        backup.verify(result, check_dump=True)
        command.assert_not_called()
    with pytest.raises(ValueError, match="仅支持"):
        backup.restore(result, "naiwa_restore_test")


def test_full_backup_media_and_decode(project):
    media = project / "media"
    for key in ("original/1.jpg", "original/1-old.jpg", "640/1.jpg", "avatars/2.png", "user_avatars/avatar.png",
                ".restore/scenes.json", ".restore/preview.png", "crawl/crawl.sqlite3"):
        file = media / key
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"{}")
    roots = {"inbox": project / "inbox", "media": media}

    def dump(path: Path):
        path.write_bytes(b"fake pg_dump")

    result = bundle.create(roots, None, project / "backup", preview=False, revision="pg_0011",
                           db_size=100, dump=dump, verify=lambda p: backup.verify(p, pending=True))
    assert result is not None
    info = json.loads((result / "manifest.json").read_bytes())
    assert info["drafts"] is None and info["revision"] == "pg_0011"
    assert info["kind"] == "full"
    assert not (result / "media/crawl").exists()
    assert not (result / "media/.restore/preview.png").exists()
    assert (result / "media/.restore/scenes.json").is_file()
    assert (result / "media/original/1-old.jpg").is_file()
    assert (result / "media/user_avatars/avatar.png").is_file()
    with patch("scripts.backup.postgres_tool", return_value="pg_restore"), patch("scripts.backup.subprocess.run") as run:
        backup.verify(result, check_dump=True)
        assert run.call_args.args[0][-1] == str(result / bundle.DUMP)
    (result / bundle.DUMP).write_bytes(b"bad")
    with pytest.raises(ValueError, match="内容变化"):
        backup.verify(result)


@pytest.mark.parametrize("bad", ["json", "version", "duplicate", "digest", "tag", "extra", "oversize"])
def test_bad_draft_files_abort_before_creating_output(project, bad):
    path = draft_file(project)
    data = json.loads(path.read_bytes())
    if bad == "json":
        path.write_bytes(b"{")
    elif bad == "oversize":
        with path.open("wb") as f:
            f.truncate(16 * bundle.MIB + 1)
    else:
        if bad == "version":
            data["version"] = 2
        elif bad == "duplicate":
            data["records"].append(data["records"][0])
        else:
            data["records"][0][bad] = "invalid"
        bundle.write_json(path, data)
    with pytest.raises(ValueError, match="草稿"):
        save(project, drafts=path)
    assert not (project / "备份").exists()


def test_reject_low_space_and_overlapping_paths(project, monkeypatch):
    with pytest.raises(ValueError, match="互相包含"):
        save(project, output=project / "inbox/new")
    with pytest.raises(ValueError, match="互相包含"):
        save(project, output=project)
    monkeypatch.setattr(bundle.shutil, "disk_usage", lambda path: SimpleNamespace(free=1))
    with pytest.raises(ValueError, match="空间不足"):
        save(project)
    assert not (project / "备份").exists()


@pytest.mark.parametrize("inbox_only", [True, False])
def test_offline_volume_fails_before_locking(project, monkeypatch, inbox_only):
    output = project / "offline" / "backup"
    exists = os.path.lexists
    visited: set[Path] = set()

    def offline(path):
        if path == output or (visited and path in output.parents):
            assert path not in visited, "重复查找不可用的磁盘根目录"
            visited.add(path)
            return False
        return exists(path)

    monkeypatch.setattr(os.path, "lexists", offline)
    with pytest.raises(ValueError, match="磁盘"):
        backup.snapshot(preview=False, inbox_only=inbox_only, output=output, drafts=None)
    assert not (project / "inbox/.review.lock").exists()
    assert not output.exists()


@pytest.mark.parametrize("where", ["source", "output", "verify", "lock"])
def test_reject_links(project, where):
    old = save(project)
    link = {"source": project / "inbox/link", "output": project / "link",
            "verify": old / "inbox/link", "lock": project / "inbox/.review.lock"}[where]
    if where == "lock":
        link.unlink()
    try:
        link.symlink_to(project, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="符号链接"):
        if where == "verify":
            backup.verify(old)
        else:
            save(project, output=link / "output" if where == "output" else None)


@pytest.mark.parametrize("action", ["cancel", "change", "corrupt"])
def test_interrupted_snapshot_never_published(project, monkeypatch, action):
    previous = save(project)
    copy = bundle.copy_source

    def interrupt(source, target):
        digest = copy(source, target)
        if action == "cancel":
            raise KeyboardInterrupt
        if action == "change":
            (project / "inbox/another.png").write_bytes(b"new file")
        if action == "corrupt":
            target.write_bytes(b"corrupt")
        return digest

    monkeypatch.setattr(bundle, "copy_source", interrupt)
    with pytest.raises(KeyboardInterrupt if action == "cancel" else ValueError):
        save(project)
    assert backup.backups(previous.parent) == [previous]
    backup.verify(previous)
    partial, = previous.parent.glob(".incomplete-*")
    with pytest.raises(ValueError, match="中断"):
        backup.verify(partial)


@pytest.mark.parametrize("issue", ["missing", "extra", "directory", "changed", "schema"])
def test_invalid_bundle(project, issue):
    folder = save(project)
    if issue == "missing":
        (folder / "inbox/同名.jpg").unlink()
    elif issue == "extra":
        (folder / "inbox/extra.txt").write_bytes(b"extra")
    elif issue == "directory":
        (folder / "inbox/extra").mkdir()
    elif issue == "changed":
        (folder / "inbox/.model.jsonl").write_bytes(b"bad")
    else:
        bundle.write_json(folder / "manifest.json", {"version": 2})
    with pytest.raises(ValueError):
        backup.verify(folder)


def test_full_rejects_remote_database(project, monkeypatch):
    monkeypatch.setattr(backup, "database_url", lambda: URL.create("postgresql", host="remote.invalid"))
    with pytest.raises(ValueError, match="本机"):
        backup.snapshot(preview=True, inbox_only=False, output=project / "backup", drafts=None)


def test_mixed_list_order_and_legacy_verification(project):
    current = save(project)
    old = current.parent / "pg-20000101-000000"
    (old / "media").mkdir(parents=True)
    (old / "archive.dump").write_bytes(b"dump")
    bundle.write_json(old / "checksums.json", backup.inventory(old))
    assert backup.backups(current.parent) == [current, old]
    assert backup.verify_backups(None, every=True, check_dump=False, output=current.parent) == 0
