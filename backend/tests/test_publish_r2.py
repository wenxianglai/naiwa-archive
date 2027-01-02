from base64 import b64encode
from hashlib import md5, sha256
from io import BytesIO
from unittest.mock import Mock

from PIL import Image
import pytest

from app.database import fixture_database
from app.models import Base
from app.services.images import placeholder
from app.services.ingest import Metadata, ingest
from scripts.publish_r2 import publish
from tests.gif_samples import gif_bytes

QUEUED_AT = "2026-12-30 11:00:00"


@pytest.fixture
def publisher(tmp_path):
    engine = fixture_database(tmp_path)
    try:
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS naiwa_ops")
            sqlite = conn.connection.driver_connection
            assert sqlite is not None
            sqlite.create_function("now", 0, lambda: "2026-12-30 12:00:00")
            conn.exec_driver_sql("""
                CREATE TABLE naiwa_ops.publish (
                    meme_id INTEGER PRIMARY KEY, digest TEXT NOT NULL,
                    staged BOOLEAN NOT NULL, queued_at TEXT NOT NULL
                )
            """)

        def enqueue(raw: bytes, staged: bool = False):
            item_id = ingest(raw, Metadata(), tmp_path, engine).id
            with engine.begin() as conn:
                conn.exec_driver_sql("""
                    INSERT INTO naiwa_ops.publish (meme_id, digest, staged, queued_at)
                    SELECT id, sha256, ?, ? FROM memes WHERE id = ?
                """, (staged, QUEUED_AT, item_id))
            return item_id

        yield engine, enqueue
    finally:
        engine.dispose()


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("failed", [False, True])
def test_publish_keeps_queue_time_until_completion(tmp_path, publisher, staged, failed):
    engine, enqueue = publisher
    raw = placeholder(1, "original")[0]
    enqueue(raw, staged)
    client = Mock()
    client.get_object.return_value = {"Body": BytesIO(raw)}
    if failed:
        client.put_object.side_effect = TimeoutError

    assert publish(engine, client, "test-bucket", None if staged else tmp_path, 1) == int(failed)
    assert client.put_object.called

    with engine.connect() as conn:
        queue = conn.exec_driver_sql("SELECT staged, queued_at FROM naiwa_ops.publish").all()
    assert queue == ([] if staged and not failed else [(staged or not failed, QUEUED_AT)])


@pytest.mark.parametrize("raw, mime, ext", [
    (gif_bytes(), "image/gif", "gif"),
    (gif_bytes(frames=1), "image/gif", "gif"),
    placeholder(1, "original"), placeholder(2, "original"),
])
def test_publish_original_and_both_covers_after_retry(tmp_path, publisher, raw, mime, ext):
    engine, enqueue = publisher
    item_id = enqueue(raw)
    folder = f"archive/{sha256(raw).hexdigest()}"
    original = f"{folder}/original.{ext}"
    client = Mock()
    client.put_object.side_effect = [TimeoutError, None, None, TimeoutError, None, None]
    client.get_object.side_effect = lambda **kwargs: {"Body": BytesIO(raw)}

    for root in (tmp_path, None):
        assert publish(engine, client, "test-bucket", root, 1) == 1
        assert publish(engine, client, "test-bucket", root, 1) == 0
        assert publish(engine, client, "test-bucket", root, 1) == 0  # no job left in this phase

    stage1, stage2, first, second, retry1, retry2 = client.put_object.call_args_list
    assert (stage1, first, second) == (stage2, retry1, retry2)
    assert stage2.kwargs == dict(Bucket="test-bucket", Key=original, Body=raw, ContentType=mime,
                                 ContentMD5=b64encode(md5(raw, usedforsecurity=False).digest()).decode())
    assert client.get_object.call_count == 2
    client.get_object.assert_called_with(Bucket="test-bucket", Key=original)
    suffix = "png" if ext == "gif" else ext
    for call, size in ((first, "320"), (second, "640")):
        assert call.kwargs["ContentType"] == ("image/png" if ext == "gif" else mime)
        assert call.kwargs["Key"] == f"{folder}/{size}.{suffix}"
        assert call.kwargs["Body"] == (tmp_path / size / f"{item_id}.{suffix}").read_bytes()
        with Image.open(BytesIO(call.kwargs["Body"])) as cover:
            cover.load()
            assert not getattr(cover, "is_animated", False)
            if ext == "gif":
                assert cover.format == "PNG" and cover.size == (200, 200)
                assert cover.getpixel((0, 0)) == (0, 0, 0, 0)
    with engine.connect() as conn:
        assert not conn.exec_driver_sql("SELECT * FROM naiwa_ops.publish").all()


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("problem", ["digest", "truncated", "frame_count", "duration_ms", "size"])
def test_bad_gif_cannot_advance_publish(tmp_path, publisher, staged, problem, monkeypatch):
    engine, enqueue = publisher
    raw = gif_bytes()
    item_id = enqueue(raw, staged)
    with engine.begin() as conn:
        if problem in ("frame_count", "duration_ms"):
            conn.exec_driver_sql(f"UPDATE memes SET {problem} = {problem} + 1")
        elif problem == "size":
            monkeypatch.setattr("app.services.gif.GIF_MAX_BYTES", len(raw) - 1)
        else:
            raw = raw[:-1]
            if problem == "truncated":
                # Matching SHA does not replace frame and container validation.
                digest = sha256(raw).hexdigest()
                conn.exec_driver_sql("UPDATE memes SET sha256=?", (digest,))
                conn.exec_driver_sql("UPDATE naiwa_ops.publish SET digest=?", (digest,))
    (tmp_path / "original" / f"{item_id}.gif").write_bytes(raw)
    client = Mock()
    client.get_object.return_value = {"Body": BytesIO(raw)}
    assert publish(engine, client, "test-bucket", None if staged else tmp_path, 1) == 1
    client.put_object.assert_not_called()
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT staged FROM naiwa_ops.publish").scalar_one() == staged


@pytest.mark.parametrize("staged", [False, True])
def test_stale_gif_job_never_acknowledges_replacement(tmp_path, publisher, staged):
    engine, enqueue = publisher
    old, new = gif_bytes(), gif_bytes(marker=1)
    item_id = enqueue(old, staged)
    digest = sha256(new).hexdigest()
    client = Mock()
    client.get_object.return_value = {"Body": BytesIO(old)}

    def replace(**kwargs):
        assert kwargs["Key"].startswith(f"archive/{sha256(old).hexdigest()}/")
        (tmp_path / "original" / f"{item_id}-new.gif").write_bytes(new)
        with engine.begin() as conn:
            conn.exec_driver_sql("UPDATE memes SET sha256=?, media_version='new'", (digest,))
            conn.exec_driver_sql("UPDATE naiwa_ops.publish SET digest=?, staged=false", (digest,))

    client.put_object.side_effect = replace
    assert publish(engine, client, "test-bucket", None if staged else tmp_path, 1) == 0
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT digest, staged FROM naiwa_ops.publish").all() == [(digest, False)]
    client.put_object.side_effect = None
    assert publish(engine, client, "test-bucket", tmp_path, 1) == 0
    assert client.put_object.call_args.kwargs["Key"] == f"archive/{digest}/original.gif"
    assert client.put_object.call_args.kwargs["Body"] == new


@pytest.mark.parametrize("staged", [False, True])
def test_job_obsolete_before_upload_skips_r2(tmp_path, publisher, staged):
    engine, enqueue = publisher
    enqueue(gif_bytes(), staged)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE naiwa_ops.publish SET digest=?", ("b" * 64,))
    client = Mock()
    assert publish(engine, client, "test-bucket", None if staged else tmp_path, 1) == 0
    client.get_object.assert_not_called()
    client.put_object.assert_not_called()


@pytest.mark.parametrize("stage", [False, True])
def test_empty_queue_does_not_create_storage_client(tmp_path, monkeypatch, stage):
    engine = fixture_database(tmp_path)
    factory = Mock(side_effect=AssertionError("no R2 client needed"))
    monkeypatch.setattr("scripts.publish_r2.storage_client", factory)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS naiwa_ops")
            conn.exec_driver_sql("CREATE TABLE naiwa_ops.publish (meme_id INTEGER, digest TEXT, staged BOOLEAN)")
            # Jobs for the other half of the pipeline must not wake this one.
            conn.exec_driver_sql("INSERT INTO naiwa_ops.publish VALUES (1, 'pending', ?)", (stage,))
        assert publish(engine, None, "test-bucket", tmp_path if stage else None, 100) == 0
        factory.assert_not_called()
    finally:
        engine.dispose()
