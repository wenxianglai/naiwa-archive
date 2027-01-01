"""Acceptance checks for the opt-in synthetic gallery."""
from hashlib import sha256

from PIL import Image
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ArchiveItem, MemeTag, Series, Tag, User, UserLike
from app.schemas.archive import SearchQuery
from app.services.archive import Archive
from app.services.ingest import Metadata, ingest
from tests.cloud_support.gallery import gallery as gallery, local_postgres as local_postgres, project as project


def snapshot(engine):
    tables = [model.__table__ for model in (ArchiveItem, Tag, Series, MemeTag, User, UserLike)]
    with engine.connect() as conn:
        return [conn.execute(select(table).order_by(*table.primary_key)).all() for table in tables]


@pytest.mark.parametrize("mode", ["metadata", "media"])
def test_reproducible_isolated_stores(gallery, mode):
    with gallery(seed=17, mode=mode) as (root, first):
        expected = snapshot(first)
        with gallery(seed=17, mode=mode) as (other, second):
            assert root != other and snapshot(second) == expected
            with Session(second) as db, db.begin():
                db.get_one(ArchiveItem, 1).name = "独立编辑"
            assert snapshot(second) != expected
            assert snapshot(first) == expected
        assert root.exists() and not other.exists()
        # Exercise an integer beyond Python 3.11's default decimal conversion limit.
        with gallery(seed=10**4300, mode=mode) as (_, third):
            assert snapshot(third) != expected
    assert not root.exists()


def test_metadata_visibility_order_and_likes(gallery):
    with gallery(seed=3) as (root, engine), Session(engine) as db:
        assert not list(root.iterdir())
        rows = db.scalars(select(ArchiveItem).order_by(ArchiveItem.id)).all()
        assert len(rows) == 6
        assert [(row.review_pending, row.deleted_at is not None) for row in rows[4:]] == [
            (True, True), (False, True),
        ]
        empty = db.scalars(select(Series.id).where(Series.name == "空合集")).one()
        assert empty not in {row.series_id for row in rows}
        users = db.scalars(select(User).order_by(User.id)).all()
        a, b = users
        assert a.username == b.username and a.login_name != b.login_name
        votes = set(db.execute(select(UserLike.user_id, UserLike.meme_id)).all())
        assert votes == {(a.id, 2), (a.id, 3), (b.id, 3)}
        for row in rows:
            assert row.likes == row.legacy_likes + sum(meme == row.id for _, meme in votes)
            assert [link.position for link in row.labels] == [0, 1]
        page = Archive(db, root, a.id).search(SearchQuery.model_validate({}))
        assert page.total == 4 and [m.id for m in page.data] == [4, 3, 2, 1]
        assert page.liked_ids == [3, 2]
        assert page.data[-1].tag == ["晚安", "月亮"] and page.data[-1].series is None
        assert page.data[-2].tag == ["月亮", "晚安"] and page.data[-2].series == "夜色"


def test_media_round_trip_and_duplicate(gallery):
    with gallery(seed=42, size=2, mode="media") as (root, engine):
        with Session(engine) as db:
            rows = db.scalars(select(ArchiveItem).order_by(ArchiveItem.id)).all()
            assert [row.extension for row in rows] == ["png", "jpg"]
            for row, codec in zip(rows, ("PNG", "JPEG"), strict=True):
                original = root / row.media_key("original")
                raw = original.read_bytes()
                assert sha256(raw).hexdigest() == row.sha256 and len(raw) == row.file_size
                with Image.open(original) as image:
                    image.load()
                    assert image.format == codec and image.size == (row.width, row.height)
                with Image.open(root / row.media_key("320")) as preview:
                    preview.load()
                    assert preview.format == codec and preview.width == 320
            first = rows[0]
            duplicate = (root / first.media_key("original")).read_bytes()
        before = snapshot(engine)
        result = ingest(duplicate, Metadata(name="重复导入"), root, engine)
        assert result.status == "duplicate" and result.id == first.id
        assert snapshot(engine) == before


def test_failure_during_setup_cleans_up(gallery, monkeypatch):
    writes = []

    def interrupted(raw, metadata, root, engine):
        assert ingest(raw, metadata, root, engine).status == "imported"
        assert any((root / "original").iterdir())
        with engine.connect() as conn:
            schema = conn.scalar(select(func.current_schema())) if engine.name == "postgresql" else None
        writes.append((root, engine, schema))
        raise OSError("synthetic interruption")

    monkeypatch.setattr("tests.cloud_support.gallery.ingest", interrupted)
    with pytest.raises(OSError, match="synthetic interruption"), gallery(seed=7, mode="media"):
        pytest.fail("incomplete fixture yielded to caller")
    (root, engine, schema), = writes
    assert not root.parent.exists()
    if engine.name == "postgresql":
        assert schema is not None and schema.startswith("naiwa_test_")
        try:
            with engine.connect() as conn:
                assert conn.scalar(select(func.to_regnamespace(schema))) is None
        finally:
            engine.dispose()
    with gallery(seed=7, size=1) as (_, fresh):
        with Session(fresh) as db:
            assert db.scalar(select(func.count()).select_from(ArchiveItem)) == 1


def test_rejects_unbounded_or_random_inputs(gallery):
    for options in ({"seed": None}, {"seed": 1, "size": 0}, {"seed": 1, "size": 25},
                    {"seed": 1, "mode": "unknown"}):
        with pytest.raises(ValueError), gallery(**options):
            pytest.fail("invalid input created a gallery")


def test_postgres_isolates_libpq_settings_and_closes_bootstrap(request, monkeypatch):
    def override_client_settings():
        monkeypatch.setenv("PGTARGETSESSIONATTRS", "standby")
        monkeypatch.setenv("PGCLIENTENCODING", "LATIN1")
        monkeypatch.setenv("PGCHANNELBINDING", "require")

    override_client_settings()
    cluster = request.getfixturevalue("local_postgres")
    build = request.getfixturevalue("gallery")
    for seed in (1, 2):
        with cluster.connect() as conn:
            bootstrap = conn.connection.driver_connection
        override_client_settings()
        with build(seed=seed, size=2) as (_, engine), Session(engine) as db:
            assert bootstrap.closed and not bootstrap.broken
            item = db.get_one(ArchiveItem, 2)
            assert item.tag == ["月亮", "晚安"] and item.series == "夜色"


def test_postgres_closes_bootstrap_on_mismatch(gallery, local_postgres, monkeypatch):
    with local_postgres.connect() as conn:
        bootstrap = conn.connection.driver_connection
    # Change only the engine's advertised URL. The real private socket stays put.
    monkeypatch.setattr(local_postgres, "url", local_postgres.url.set(database="synthetic_mismatch"))
    with pytest.raises(RuntimeError, match="private PostgreSQL socket"), gallery(seed=1):
        pytest.fail("accepted a mismatched bootstrap URL")
    assert bootstrap.closed and not bootstrap.broken
