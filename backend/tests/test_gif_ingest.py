from hashlib import sha256
from io import BytesIO
import json
import os
from unittest.mock import patch

from PIL import Image
import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import ArchiveItem
from app.services.ingest import Metadata, PREVIEW_SIZES, decode, ingest, prepare
from scripts.import_images import run
from tests.gif_samples import gif_bytes
from tests.stores import store
from tests.test_ingest import sample


@pytest.mark.parametrize("size, frames", [((200, 200), 2), ((800, 400), 1)])
def test_archive_prepares_both_static_covers(size, frames):
    raw = gif_bytes(size=size, frames=frames)
    item, files = prepare(raw, sha256(raw).hexdigest())
    assert (item.width, item.height) == size
    assert item.extension == "gif" and item.file_size == len(raw)
    assert (item.frame_count, item.duration_ms) == (frames, frames * 80)
    assert set(files) == {"original", "320", "640"}
    assert files["original"] == raw
    for key in PREVIEW_SIZES:
        limit = int(key)
        with Image.open(BytesIO(files[key])) as cover:
            assert cover.format == "PNG" and getattr(cover, "n_frames", 1) == 1
            assert cover.get_format_mimetype() == "image/png"
            assert cover.size == (size if size[0] < limit else (limit, limit // 2))
            assert cover.mode == "RGBA"
            assert cover.getpixel((0, 0)) == (0, 0, 0, 0)
            assert cover.getpixel((cover.width // 3, cover.height // 3)) == (40, 180, 0, 255)


@pytest.mark.parametrize("raw", [gif_bytes(), gif_bytes(frames=1)])
def test_static_decoder_stays_static(raw):
    with pytest.raises(Image.UnidentifiedImageError):
        decode(raw)


def test_small_static_still_reuses_original():
    raw = sample()
    item, files = prepare(raw, sha256(raw).hexdigest())
    assert (item.frame_count, item.duration_ms) == (1, None)
    assert files == {"original": raw}


def test_folder_preflight_bad_tail_exact_duplicates_and_retry(tmp_path, capsys):
    root, source, inbox = tmp_path / "media", tmp_path / "inputs", tmp_path / "inbox"
    source.mkdir()
    gif = gif_bytes()
    files = {"01.gif": gif, "02.img": gif, "03.jpg": sample(codec="JPEG", mode="RGB"),
             "04.GIF": gif[:-2], "05.png": gif, "06.gif": sample(), "07": gif_bytes(frames=1)}
    for name, raw in files.items():
        (source / name).write_bytes(raw)

    def check(dry_run, summary):
        assert run(source, root, Metadata(tag=["测试"]), None, dry_run, engine=engine) == 1
        *rows, totals = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert totals == {"summary": summary, "total": len(files)}
        assert [r["file"] for r in rows if r["status"] == "error"] == ["04.GIF", "05.png", "06.gif"]
        assert all("GIF" in r["message"] for r in rows if r["status"] == "error")

    with store(root) as engine:
        check(True, {"ready": 3, "duplicate": 1, "error": 3})
        assert not inbox.exists()
        check(False, {"queued": 3, "duplicate": 1, "error": 3})
        check(False, {"duplicate": 4, "error": 3})
        assert {p.name for p in inbox.iterdir() if not p.name.startswith(".")} == {"01.gif", "03.jpg", "07.gif"}
        assert (inbox / "01.gif").read_bytes() == gif
        assert len(list((inbox / ".drafts").glob("*.json"))) == 3
        assert not (root / "original").exists()


def test_failed_cover_write_removes_only_our_files(tmp_path):
    raw = gif_bytes()
    fsync = os.fsync

    def fail_last(fd):
        opened = os.fstat(fd)
        for path in (tmp_path / "640").glob("*.png"):
            if os.path.samestat(opened, path.stat()):
                # Simulate a concurrent owner taking the first preview's path.
                other = tmp_path / "other"
                other.write_bytes(b"owned by another writer")
                other.replace(tmp_path / "320" / path.name)
                raise OSError("full")
        fsync(fd)

    with store(tmp_path) as engine:
        with patch("os.fsync", fail_last), pytest.raises(OSError, match="full"):
            ingest(raw, Metadata(), tmp_path, engine)
        with Session(engine) as db:
            assert db.scalar(select(ArchiveItem)) is None
        assert not list((tmp_path / "original").iterdir()) and not list((tmp_path / "640").iterdir())
        orphan, = (tmp_path / "320").iterdir()
        assert ingest(raw, Metadata(), tmp_path, engine).status == "imported"
        assert orphan.read_bytes() == b"owned by another writer"
        with Session(engine) as db:
            row = db.scalars(select(ArchiveItem)).one()
            assert (tmp_path / row.media_key("original")).read_bytes() == raw
            assert (tmp_path / row.media_key("320")) != orphan


@pytest.mark.parametrize("moment, expected", [("before_commit", "imported"), ("after_commit", "duplicate")])
def test_interrupted_commit_preserves_original_and_covers(tmp_path, moment, expected):
    def interrupt(session):
        raise RuntimeError("connection interrupted")

    raw = gif_bytes()
    with store(tmp_path) as engine:
        event.listen(Session, moment, interrupt)
        try:
            with pytest.raises(RuntimeError, match="connection interrupted"):
                ingest(raw, Metadata(), tmp_path, engine)
        finally:
            event.remove(Session, moment, interrupt)
        previous = {p: p.read_bytes() for folder in ("original", "320", "640")
                    for p in (tmp_path / folder).iterdir()}
        assert len(previous) == 3
        result = ingest(raw, Metadata(), tmp_path, engine)
        assert result.status == expected
        assert all(p.read_bytes() == contents for p, contents in previous.items())
        with Session(engine) as db:
            row = db.scalars(select(ArchiveItem)).one()
            assert row.id == result.id and row.frame_count == 2 and row.duration_ms == 160
            assert (tmp_path / row.media_key("original")).read_bytes() == raw
