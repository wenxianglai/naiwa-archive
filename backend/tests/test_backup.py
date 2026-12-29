import json
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.backup import backup, inventory, utility, verify


def test_backup_excludes_restore_workspace(tmp_path):
    source = tmp_path / "library"
    for name in (".restore/tmp/source.jpg", "original/1.jpg", "original/.restore/old.png"):
        file = source / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"image")

    def dump(*args):
        Path(args[-1]).write_bytes(b"dump")

    with (patch("scripts.backup.storage_root", return_value=source),
          patch("scripts.backup.BACKUPS", tmp_path / "backups"),
          patch("scripts.backup.create_engine"), patch("scripts.backup.utility", side_effect=dump)):
        saved = backup()
    assert set(inventory(saved)) == {"archive.dump", "media/original/1.jpg", "media/original/.restore/old.png"}


@pytest.mark.parametrize("separator", ["/", "\\"])
def test_backup_paths_and_changed_files(tmp_path, separator):
    (tmp_path / "archive.dump").write_bytes(b"dump")
    image = tmp_path / "media/original/1.jpg"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"original")
    files = inventory(tmp_path)
    assert set(files) == {"archive.dump", "media/original/1.jpg"}
    manifest = {name.replace("/", separator): digest for name, digest in files.items()}
    (tmp_path / "checksums.json").write_text(json.dumps(manifest), encoding="utf-8")
    verify(tmp_path)
    image.write_bytes(b"changed")
    with pytest.raises(ValueError, match="校验不一致"):
        verify(tmp_path)


def test_backup_rejects_colliding_keys(tmp_path):
    (tmp_path / "archive.dump").write_bytes(b"dump")
    (tmp_path / "media").mkdir()
    (tmp_path / "media/1.jpg").write_bytes(b"original")
    files = inventory(tmp_path)
    files["media\\1.jpg"] = files["media/1.jpg"]
    (tmp_path / "checksums.json").write_text(json.dumps(files), encoding="utf-8")
    with pytest.raises(ValueError, match="校验不一致"):
        verify(tmp_path)


def test_missing_postgres_utility(tmp_path, monkeypatch):
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    with patch("scripts.backup.shutil.which", return_value=None):
        with pytest.raises(ValueError, match="pg_dump.*PATH"):
            utility("pg_dump", None)


@pytest.mark.parametrize("tool", ["pg_dump", "pg_restore"])
def test_windows_postgres_tools_without_path(tmp_path, monkeypatch, tool):
    from scripts import backup
    monkeypatch.setattr(backup.sys, "platform", "win32")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    for version in ("9", "17", "18", "old"):
        folder = tmp_path / "PostgreSQL" / version / "bin"
        folder.mkdir(parents=True)
        if version != "18":
            (folder / (tool + ".exe")).touch(mode=0o755)
    with patch("scripts.backup.shutil.which", return_value=None):
        assert backup.postgres_tool(tool) == str(tmp_path / "PostgreSQL/17/bin" / (tool + ".exe"))
    with patch("scripts.backup.shutil.which", return_value="custom"):
        assert backup.postgres_tool(tool) == "custom"


def make_backup(folder):
    (folder / "media").mkdir(parents=True)
    (folder / "media/1.jpg").write_bytes(b"example")
    (folder / "archive.dump").write_bytes(b"dump")
    (folder / "checksums.json").write_text(json.dumps(inventory(folder)), encoding="utf-8")
    return folder


def test_backup_diagnostics(tmp_path):
    folder = make_backup(tmp_path)
    (folder / "media/1.jpg").unlink()
    (folder / "media/2.jpg").write_bytes(b"extra")
    (folder / "archive.dump").write_bytes(b"damaged")
    with pytest.raises(ValueError) as err:
        verify(folder)
    assert all(msg in str(err.value) for msg in ("缺失 media/1.jpg", "多出 media/2.jpg", "内容变化 archive.dump"))


def test_invalid_manifest_and_links(tmp_path):
    folder = make_backup(tmp_path)
    manifest = folder / "checksums.json"
    text = manifest.read_text(encoding="utf-8")
    for invalid in ("[]", "{}", '{"archive.dump": 123}', text[:-1] + ", " + text[1:]):
        manifest.write_text(invalid, encoding="utf-8")
        with pytest.raises(ValueError):
            verify(folder)
    manifest.write_text(text, encoding="utf-8")
    (folder / "media").rename(folder / "outside")
    try:
        (folder / "media").symlink_to(folder / "outside", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="符号链接"):
        verify(folder)


@pytest.mark.parametrize("location", [".", "media", "media/original"])
@pytest.mark.parametrize("check", [inventory, verify])
def test_backup_rejects_junctions(tmp_path, location, check):
    winapi = pytest.importorskip("_winapi", reason="Windows 目录联接")
    folder = make_backup(tmp_path / "backup")
    (folder / "media/original").mkdir()
    (folder / "media/1.jpg").rename(folder / "media/original/1.jpg")
    (folder / "checksums.json").write_text(json.dumps(inventory(folder)), encoding="utf-8")
    link = folder / location
    outside = link.rename(tmp_path / "outside")
    winapi.CreateJunction(str(outside), str(link))
    with pytest.raises(ValueError):
        check(folder)


def test_latest_all_and_custom_folder(tmp_path, monkeypatch, capsys):
    from scripts import backup
    monkeypatch.setattr(backup, "BACKUPS", tmp_path)
    with pytest.raises(ValueError, match="找不到"):
        backup.verify_backups(None, every=False, check_dump=False)
    old = make_backup(tmp_path / "pg-20261002")
    new = tmp_path / "pg-20261201"
    new.mkdir()
    (tmp_path / "other").mkdir()
    assert backup.backups() == [new, old]
    assert backup.verify_backups(None, every=False, check_dump=False) == 1
    assert old.name not in capsys.readouterr().out
    assert backup.verify_backups(None, every=True, check_dump=False) == 1
    assert old.name in capsys.readouterr().out
    assert backup.verify_backups(old, every=False, check_dump=False) == 0


def test_optional_decode_has_no_database_target(tmp_path):
    import os
    folder = make_backup(tmp_path)
    with patch("scripts.backup.postgres_tool", return_value="pg_restore"), patch("scripts.backup.subprocess.run") as run:
        verify(folder)
        run.assert_not_called()
        verify(folder, check_dump=True)
        run.assert_called_once_with(["pg_restore", "--file", os.devnull, str(folder / "archive.dump")], check=True)
