import hashlib
import json
import sys
from unittest.mock import patch

import pytest

from deploy.cloud.admin import avatar_transfer


@pytest.mark.parametrize("missing", [False, True])
def test_collect_checks_original_and_selects_snapshot_tag(tmp_path, monkeypatch, missing):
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
        return {"public.memes": 1}, [(42, None, "png", hashlib.sha256(b"example").hexdigest())], [avatar]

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
        assert tag == ("naiwa-partial" if missing else b.TAG)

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
