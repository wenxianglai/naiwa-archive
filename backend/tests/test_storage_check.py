from datetime import datetime, timezone
import hashlib
import json
import sys
from unittest.mock import patch

import pytest
from PIL import Image
from sqlalchemy.orm import Session

from app.models import ArchiveItem, Avatar
from app.services.ingest import Metadata, _store_approved as ingest
from scripts.storage_check import main, scan
from tests.stores import store
from tests.test_ingest import sample


@pytest.fixture()
def library(tmp_path):
    root = tmp_path / "media"
    with store(tmp_path / "db") as engine:
        root.mkdir()
        yield root, engine


def test_boundaries_orientation_and_disabled_media(library):
    root, engine = library
    exif = Image.Exif()
    exif[274] = 6
    for raw in (sample(), sample((640, 480), "RGB", "JPEG", exif=exif), sample((801, 410))):
        ingest(raw, Metadata(), root, engine)
    with Session(engine) as db, db.begin():
        db.get_one(ArchiveItem, 3).deleted_at = datetime.now(timezone.utc)
        db.add(Avatar(name="test", filename="face.png", is_active=False))
    (root / "avatars").mkdir()
    (root / "avatars/face.png").write_bytes(sample((256, 256)))
    report = scan(root, engine)
    assert (report.originals, report.previews, report.avatars) == (3, 3, 1)
    assert not report.errors and not report.warnings
    (root / "avatars/face.png").unlink()
    (root / "320/3.png").unlink()
    (root / "original/1.png").unlink()
    assert {e.code for e in scan(root, engine).errors} == {"missing_avatar", "missing_preview", "missing_original"}


@pytest.mark.parametrize(("original", "wrong"), [
    ((640, 2), (320, 2)),
    ((800, 400), (320, 161)),
    ((900, 4), (320, 1)),
    ((4, 900), (2, 320)),
    ((15, 640), (8, 320)),
    ((1, 1500), (2, 320)),
    ((1000, 999), (320, 319)),
])
def test_preview_must_match_ingest_dimensions(library, original, wrong):
    root, engine = library
    ingest(sample(original), Metadata(), root, engine)
    assert not scan(root, engine).errors
    (root / "320/1.png").write_bytes(sample(wrong))
    issue, = scan(root, engine).errors
    assert (issue.code, issue.path) == ("dimensions_mismatch", "320/1.png")


def test_damaged_archive_continues_read_only(library, monkeypatch, capsys):
    root, engine = library
    ingest(sample((800, 400)), Metadata(), root, engine)
    ingest(sample(), Metadata(), root, engine)
    (root / "original/1.png").write_bytes(sample((510, 500), "RGB", "JPEG"))
    (root / "original/2.png").write_bytes(b"truncated")
    (root / "320/1.png").write_bytes(sample((320, 320)))
    (root / "640/1.png").write_bytes(b"truncated")
    (root / "original/999.jpg").write_bytes(b"do not delete")

    def inventory():
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}

    before = inventory()
    monkeypatch.setattr(sys, "argv", ["storage_check", "--json"])
    with patch("scripts.storage_check.database", return_value=engine), patch(
        "scripts.storage_check.storage_root", return_value=root
    ):
        assert main() == 1
    data = json.loads(capsys.readouterr().out)
    assert {e["code"] for e in data["errors"]} == {
        "hash_mismatch", "size_mismatch", "format_mismatch", "dimensions_mismatch",
        "corrupt_original", "corrupt_preview",
    }
    assert ("dimensions_mismatch", "320/1.png") in {(e["code"], e["path"]) for e in data["errors"]}
    assert [e["path"] for e in data["warnings"]] == ["original/999.jpg"]
    assert inventory() == before


def test_restore_and_replaced_versions(library):
    root, engine = library
    raw = sample((350, 230))
    ingest(sample((801, 389)), Metadata(), root, engine, previous=raw)
    source = next(p for p in (root / "original").iterdir() if p.read_bytes() == raw)
    (root / "original/1.jpg").write_bytes(sample((500, 220), "RGB", "JPEG"))
    (root / "320/1.jpg").write_bytes(sample((320, 141), "RGB", "JPEG"))
    (root / ".restore").mkdir()
    (root / ".restore/scenes.json").write_text("{}", encoding="utf-8")
    report = scan(root, engine)
    assert not report.errors and not report.warnings
    assert report.history == 3 and report.previews == 2
    source.write_bytes(b"wrong")
    issue, = scan(root, engine).errors
    assert issue.code == "missing_restore_source" and hashlib.sha256(raw).hexdigest() in issue.detail


def test_scan_rejects_junctions(library, tmp_path):
    winapi = pytest.importorskip("_winapi", reason="Windows 目录联接")
    root, engine = library
    ingest(sample(), Metadata(), root, engine)
    link = root / "original"
    outside = link.rename(tmp_path / "outside")
    winapi.CreateJunction(str(outside), str(link))
    issue, = scan(root, engine).errors
    assert (issue.code, issue.path) == ("unsafe_path", "original")

    alias = tmp_path / "alias"
    winapi.CreateJunction(str(root), str(alias))
    with pytest.raises(ValueError):
        scan(alias, engine)


def test_symlink_and_unsafe_filename(library, tmp_path):
    root, engine = library
    ingest(sample(), Metadata(), root, engine)
    with Session(engine) as db, db.begin():
        db.add(Avatar(name="bad", filename="../other.png"))
    assert scan(root, engine).errors[0].code == "unsafe_path"
    outside = tmp_path / "other"
    (root / "original").rename(outside)
    try:
        (root / "original").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert {e.path for e in scan(root, engine).errors} == {"original", "avatars/../other.png"}
