import json
from unittest.mock import patch

import pytest

from scripts.backup import inventory, utility, verify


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


def test_missing_postgres_utility():
    with patch("scripts.backup.shutil.which", return_value=None):
        with pytest.raises(ValueError, match="pg_dump.*PATH"):
            utility("pg_dump", None)
