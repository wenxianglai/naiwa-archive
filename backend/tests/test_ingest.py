from hashlib import sha256
from io import BytesIO
import json

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.stores import store, record_scan
from app.models import ArchiveItem
from app.services.ingest import Metadata, ingest
from scripts.import_images import run


def sample(size=(320, 220), mode="RGBA", codec="PNG", **opts):
    buffer = BytesIO()
    with Image.new(mode, size) as picture:
        picture.save(buffer, codec, **opts)
    return buffer.getvalue()


@pytest.fixture()
def archive(tmp_path):
    root = tmp_path / "archive"
    with store(root) as engine:
        yield root, engine


@pytest.mark.parametrize("issues", [None, ["watermark"], []])
def test_script_only_queues(archive, tmp_path, capsys, issues):
    root, engine = archive
    source = tmp_path / "input"
    source.mkdir()
    raw = sample()
    (source / "pending.png").write_bytes(raw)
    if issues is not None:
        record_scan(root, sha256(raw).hexdigest(), issues)
    assert run(source, root, Metadata(), None, False, engine=engine) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["summary"] == {"queued": 1}
    assert (tmp_path / "inbox/pending.png").read_bytes() == raw
    assert not (root / "original").exists()
    with Session(engine) as session:
        assert session.scalar(select(ArchiveItem.id)) is None


def test_import_and_reopen(archive, tmp_path, capsys):
    root, engine = archive
    source = tmp_path / "inputs"
    source.mkdir()
    original = sample((800, 400))
    (source / "10.img").write_bytes(sample((400, 200), "RGB", "JPEG"))
    (source / "2.png").write_bytes(original)
    (source / "11").write_bytes(original)
    (source / ".hidden").write_bytes(original)
    (source / "nested").mkdir()
    manifest = source / "manifest.json"
    manifest.write_text(
        '{"2.png":{"name":" 画作 ","tag":[" 艺术 ","艺术"],"series":null}}',
        encoding="utf-8",
    )
    defaults = Metadata(tag=["经典"], series="画廊")

    assert run(source, root, defaults, manifest, True, engine=engine) == 0
    assert not (root / "original").exists()
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["summary"] == {"ready": 2, "duplicate": 1}
    assert not (tmp_path / "inbox").exists()
    assert run(source, root, defaults, manifest, False, engine=engine) == 0
    assert run(source, root, defaults, manifest, False, engine=engine) == 0
    output = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert output[3]["summary"] == {"queued": 2, "duplicate": 1}
    assert output[-1]["summary"] == {"duplicate": 3}
    assert not (root / "original").exists()
    inbox = tmp_path / "inbox"
    for line in output[:2]:
        raw = (source / line["file"]).read_bytes()
        draft = inbox / ".drafts" / (line["digest"] + ".json")
        ingest(raw, Metadata.model_validate_json(draft.read_bytes()), root, engine)
    with Session(engine) as session:
        first, second = session.scalars(select(ArchiveItem).order_by(ArchiveItem.id)).all()
        assert first.as_meme().model_dump(exclude={"created_at"}) == {
            "id": 1, "tag": ["艺术"], "series": None, "likes": 0,
            "name": "画作", "width": 800, "height": 400}
        assert second.name is None
        assert second.tag == ["经典"] and second.series == "画廊"
        assert second.extension == "jpg" and second.id == 2
        assert (root / first.media_key("original")).read_bytes() == original
        for limit in ("320", "640"):
            with Image.open(root / first.media_key(limit)) as picture:
                assert picture.size == (int(limit), int(limit) // 2)
                assert picture.mode == "RGBA"
                pixel = picture.getpixel((0, 0))
                assert isinstance(pixel, tuple) and pixel[3] == 0
        assert second.media_key("640") == second.media_key("original")
        assert not (root / "640/2.jpg").exists()
    assert (source / "2.png").read_bytes() == original


def test_orientation_and_exact_boundary(archive):
    root, engine = archive
    exif = Image.Exif()
    exif[274] = 6
    jpeg = sample((640, 480), "RGB", "JPEG", exif=exif)
    assert ingest(jpeg, Metadata(), root, engine).id == 1
    with Session(engine) as session:
        row = session.get_one(ArchiveItem, 1)
        assert (row.width, row.height) == (480, 640)
        assert (root / row.media_key("640")).read_bytes() == jpeg
        with Image.open(root / row.media_key("320")) as thumb:
            assert thumb.size == (240, 320)


def test_bad_files_do_not_consume_ids(archive, tmp_path, capsys):
    root, engine = archive
    source = tmp_path / "input"
    source.mkdir()
    (source / "bad.png").write_bytes(sample()[:40])
    (source / "gif.jpg").write_bytes(sample(mode="RGB", codec="GIF"))
    (source / "multi.png").write_bytes(sample(save_all=True, append_images=[Image.new("RGBA", (320, 220), "red")]))
    (source / "ok").write_bytes(sample())
    assert run(source, root, Metadata(), None, False, engine=engine) == 1
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["summary"] == {"error": 3, "queued": 1}
    assert not (root / "original").exists()
    ingest(sample(), Metadata(), root, engine)
    with Session(engine) as session:
        row = session.scalars(select(ArchiveItem)).one()
        assert row.id == 1 and row.media_key("320") == "original/1.png"
        assert not (root / "320").exists()


def test_orphan_does_not_block_or_overwrite(archive):
    root, engine = archive
    path = root / "640/1.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"existing")
    raw = sample((801, 601))
    result = ingest(raw, Metadata(), root, engine)
    assert result.status == "imported"
    assert path.read_bytes() == b"existing"
    assert not (root / "original/1.png").exists()
    assert not (root / "320/1.png").exists()
    with Session(engine) as session:
        row = session.get_one(ArchiveItem, result.id)
        assert row.media_version
        assert (root / row.media_key("original")).read_bytes() == raw
        assert (root / row.media_key("640")).read_bytes() != b"existing"


def test_manifest_fails_before_writes(archive, tmp_path):
    root, engine = archive
    source = tmp_path / "input"
    source.mkdir()
    (source / "a.png").write_bytes(sample())
    manifest = source / "manifest.json"
    for bad in ['{"a.png":{"likes":77}}', '{"missing.jpg":{}}', '{"a.png":{"tag":[" "]}}']:
        manifest.write_text(bad)
        with pytest.raises(ValueError):
            run(source, root, Metadata(), manifest, False, engine=engine)
    assert not (root / "original").exists()


def test_no_id_reuse(archive):
    root, engine = archive
    assert ingest(sample(), Metadata(), root, engine).id == 1
    with Session(engine) as session, session.begin():
        session.delete(session.get(ArchiveItem, 1))
    assert ingest(sample((100, 100)), Metadata(), root, engine).id == 2


@pytest.mark.parametrize("mode,codec,size", [
    ("RGB", "JPEG", (1701, 937)),
    ("RGBA", "PNG", (931, 1703)),
    ("P", "PNG", (1280, 641)),
    ("L", "PNG", (1, 800)),
    ("CMYK", "JPEG", (1100, 1)),
])
def test_previews_match_independent_pillow_thumbnails(mode, codec, size):
    from app.services.ingest import decode, prepare

    raw = sample(size, mode, codec, **({"transparency": 0} if mode == "P" else {}))
    _, files = prepare(raw, "a" * 64)
    assert files["original"] is raw
    _, image = decode(raw)
    with image:
        for key in ("320", "640"):
            with image.convert("RGBA" if mode in ("RGBA", "P") else "RGB") as thumb:
                thumb.thumbnail((int(key), int(key)), Image.Resampling.LANCZOS)
                thumb.info.clear()
                expected = BytesIO()
                thumb.save(expected, codec, **({"quality": 88} if codec == "JPEG" else {}))
                assert files[key] == expected.getvalue()
