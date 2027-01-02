import base64
import hashlib
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from sqlalchemy.orm import Session


def test_hydrate(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "backend"))
    from app.database import fixture_database
    from app.models import Base
    from app.services.ingest import prepare
    from deploy.cloud.admin import bootstrap

    sample = BytesIO()
    Image.new("RGB", (800, 680), "#4098aa").save(sample, format="PNG")
    raw = sample.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    item, files = prepare(raw, sha)
    item.id = 789

    class Store:
        fetches = 0

        def get_object(self, Bucket, Key):
            self.fetches += 1
            if Key == "private-transfer/inbox/" + sha:
                return {"Body": BytesIO(raw)}
            for size in files:
                if Key == item.r2_key(size):
                    return {"Body": BytesIO(files[size])}
            raise ValueError("bad key")

    store = Store()
    root = tmp_path
    db = fixture_database(root)
    Base.metadata.create_all(db)
    with Session(db, expire_on_commit=False) as s:
        s.add(item)
        s.commit()
    monkeypatch.setenv("NAIWA_STORAGE", str(root))
    monkeypatch.setenv("R2_BUCKET", "test")
    monkeypatch.setenv("INBOX_SEED", sha)
    monkeypatch.setenv("INBOX_NAME", base64.b64encode(b"pending.png").decode())
    with (
        patch.object(bootstrap, "database", return_value=db),
        patch.object(bootstrap, "client", return_value=store),
    ):
        bootstrap.hydrate()
        assert store.fetches == 4
        assert (root / "inbox" / "pending.png").read_bytes() == raw
        for size in files:
            assert (root / item.media_key(size)).read_bytes() == files[size]
        (root / "inbox" / "pending.png").unlink()
        bootstrap.hydrate()
        assert store.fetches == 4 and not (root / "inbox" / "pending.png").exists()
        (root / item.media_key("original")).write_bytes(b"bad")
        with pytest.raises(RuntimeError, match="digest mismatch"):
            bootstrap.hydrate()
    db.dispose()


def test_hydrate_gif_recreates_covers_and_never_clobbers_inbox(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "backend"))
    from app.database import fixture_database
    from app.models import ArchiveItem, Base
    from app.services.ingest import prepare
    from deploy.cloud.admin import bootstrap
    from tests.gif_samples import gif_bytes

    raw, seed, other = gif_bytes(), gif_bytes(marker=3), gif_bytes(marker=7)
    item, files = prepare(raw, hashlib.sha256(raw).hexdigest())
    item.id = 7
    key = item.r2_key("original")
    digest = hashlib.sha256(seed).hexdigest()
    seed_key = "private-transfer/inbox/" + digest
    fetched = []

    class Bucket:
        def get_object(self, Bucket, Key):
            fetched.append(Key)
            return {"Body": BytesIO({key: raw, seed_key: seed}[Key])}

    db = fixture_database(tmp_path)
    Base.metadata.create_all(db)
    with Session(db, expire_on_commit=False) as s:
        s.add(item)
        s.commit()
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "pending.gif").write_bytes(other)
    # None of these is a usable waiting or rejected copy of the seed.
    ignored = ["wrong.jpg", ".hidden.gif", "junk/nested.gif", "退回/未知目录/ignored.gif"]
    for name in ignored:
        (inbox / name).parent.mkdir(parents=True, exist_ok=True)
        (inbox / name).write_bytes(seed)
    monkeypatch.setenv("NAIWA_STORAGE", str(tmp_path))
    monkeypatch.setenv("R2_BUCKET", "test")
    monkeypatch.setenv("INBOX_SEED", digest)
    monkeypatch.setenv("INBOX_NAME", base64.b64encode(b"pending.gif").decode())
    monkeypatch.setattr(bootstrap, "database", lambda: db)
    monkeypatch.setattr(bootstrap, "client", Bucket)
    bootstrap.hydrate()
    assert fetched == [key, seed_key]
    assert (inbox / "pending.gif").read_bytes() == other
    assert all((inbox / name).read_bytes() == seed for name in ignored)
    previous = inbox / f"pending-{digest[:8]}.gif"
    assert previous.read_bytes() == seed
    for size, data in files.items():
        assert (tmp_path / item.media_key(size)).read_bytes() == data
    (tmp_path / "320/7.png").write_bytes(raw)
    (tmp_path / "640/7.png").unlink()
    rejected = inbox / "退回/不合适/old.gif"
    rejected.parent.mkdir(parents=True)
    previous.rename(rejected)
    (inbox / "wrong.jpg").unlink()
    (tmp_path / ".inbox-seeded").unlink()
    bootstrap.hydrate()
    assert fetched == [key, seed_key] and rejected.read_bytes() == seed and not previous.exists()
    for size in ("320", "640"):
        with Image.open(tmp_path / item.media_key(size)) as cover:
            assert cover.format == "PNG" and cover.size == (200, 200)
            assert not getattr(cover, "is_animated", False) and cover.getpixel((0, 0))[3] == 0
    with Session(db) as s, s.begin():
        s.get_one(ArchiveItem, item.id).duration_ms = 500
    with pytest.raises(RuntimeError, match="inconsistent GIF metadata"):
        bootstrap.hydrate()
    (tmp_path / "original/7.gif").write_bytes(seed)
    with pytest.raises(RuntimeError, match="digest mismatch"):
        bootstrap.hydrate()
    db.dispose()


def test_inbox_seed_respects_suffix_and_rejection_for_static_media(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "backend"))
    from deploy.cloud.admin.bootstrap import inbox_has

    data = BytesIO()
    Image.new("RGB", (40, 40)).save(data, "PNG")
    digest = hashlib.sha256(data.getvalue()).hexdigest()
    path = tmp_path / "waiting.gif"
    path.write_bytes(data.getvalue())
    assert not inbox_has(tmp_path, digest)
    valid = tmp_path / "correct.PNG"
    valid.write_bytes(data.getvalue())
    assert inbox_has(tmp_path, digest)
    valid.unlink()
    rejected = tmp_path / "退回/重复了"
    rejected.mkdir(parents=True)
    path.rename(rejected / path.name)
    assert inbox_has(tmp_path, digest)
    path.write_bytes(data.getvalue())
    assert not inbox_has(tmp_path, digest)  # An active waiting group takes priority over old rejections.


def test_hydrate_active_merge_before_undo_from_original_objects_only(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "backend"))
    from fastapi.testclient import TestClient
    from admin.server import create_app
    from app.database import fixture_database
    from app.models import Base
    from app.services.ingest import Metadata, ingest
    from deploy.cloud.admin import bootstrap
    from tests.gif_samples import gif_bytes
    from tests.test_gif_lifecycle import commit, replacement
    from tests.test_ingest import sample

    original = tmp_path / "source"
    restored = tmp_path / "recovered"
    original.mkdir()
    restored.mkdir()
    db = fixture_database(original)
    Base.metadata.create_all(db)
    first, second, final = sample(), gif_bytes(), sample((41, 22))
    for data in (first, second):
        ingest(data, Metadata(), original, db)
    app = create_app(original, engine=db, inbox=original / "inbox", cloud=True)
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-Naiwa-Admin": "1"}) as client:
        merged = commit(client, "/merges", ids=[1, 2], target_id=1, media_id=2)
        replacement(client, second, final, name="static.png")
    stored = {f"archive/{hashlib.sha256(raw).hexdigest()}/original.{ext}": raw
              for raw, ext in [(first, "png"), (second, "gif"), (final, "png")]}

    class Bucket:
        def get_object(self, Bucket, Key):
            return {"Body": BytesIO(stored[Key])}

    monkeypatch.setenv("NAIWA_STORAGE", str(restored))
    monkeypatch.setenv("R2_BUCKET", "test")
    monkeypatch.delenv("INBOX_SEED", raising=False)
    monkeypatch.setattr(bootstrap, "database", lambda: db)
    monkeypatch.setattr(bootstrap, "client", Bucket)
    bootstrap.hydrate()
    app = create_app(restored, engine=db, inbox=restored / "inbox", cloud=True)
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-Naiwa-Admin": "1"}) as client:
        commit(client, f"/merges/{merged['id']}/undo", resolve={"media": "current"})
        assert client.get("/library/2/image").content == second
        for size in ("320", "640"):
            assert client.get(f"/library/2/image?size={size}").content == (original / size / "2.png").read_bytes()
    db.dispose()
