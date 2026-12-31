"""Small, isolated synthetic archives for query and media tests."""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from typing import Literal

import pytest
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from app import database
from app.models import ArchiveItem, Series, Tag, User, UserLike
from app.services.ingest import Metadata, ingest
from app.services.labels import set_labels
from tests.stores import store
from tests.test_ingest import sample

# Import both the app and the restore fixture under the same guard. The latter
# also imports app.main indirectly via the admin checks.
_APP_KEYS = ("NAIWA_ORIGINS", "NAIWA_SEARCH_URL", "NAIWA_SEARCH_MODELS",
             "NAIWA_ALLOW_CUSTOM_AVATAR", "NAIWA_SECURE_COOKIE")
with pytest.MonkeyPatch.context() as _startup:
    _startup.setattr(database, "dotenv_values", lambda *args, **kwargs: {})
    for _key in _APP_KEYS:
        _startup.delenv(_key, raising=False)
    from app.main import create_app as create_app
    from tests.test_restore_drill import local_postgres as local_postgres

Mode = Literal["metadata", "media"]
EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _populate(root: Path, engine: Engine, seed: int, size: int, mode: Mode) -> None:
    rng = Random(seed)
    for index in range(size):
        width, height = 336 + index, rng.randrange(100, 200)
        tags = ["晚安", "月亮"]
        metadata = Metadata(
            name=f"{rng.choice(('小蛙', '青蛙', '树蛙'))}第{index + 1}张",
            tag=tags if index % 2 == 0 else tags[::-1],
            series="夜色" if index % 3 else None,
        )
        if mode == "media":
            raw = sample((width, height), "RGB", "JPEG" if index % 2 else "PNG")
            if ingest(raw, metadata, root, engine).status != "imported":
                raise ValueError("Synthetic sample was not unique")
        else:
            # Query-only placeholders. Never use these digests or sizes to check files.
            item = ArchiveItem(name=metadata.name, extension="jpg" if index % 2 else "png",
                               width=width, height=height, file_size=width * height * 3,
                               sha256=sha256(f"fixture:{seed:x}:{index}".encode()).hexdigest())
            with Session(engine) as db, db.begin():
                set_labels(db, item, metadata.tag, metadata.series)
                db.add(item)

    with Session(engine) as db, db.begin():
        # Ingest and label resolution use database clocks. Freeze the entire fixture.
        db.execute(update(Tag).values(created_at=EPOCH))
        db.execute(update(Series).values(created_at=EPOCH))
        db.add(Series(name="空合集", created_at=EPOCH))
        users = [User(username="小蛙", login_name=login, password_hash="!",
                      created_at=EPOCH, updated_at=EPOCH) for login in ("frog_a", "frog_b")]
        db.add_all(users)
        db.flush()
        for index, row in enumerate(db.scalars(select(ArchiveItem).order_by(ArchiveItem.id))):
            created = EPOCH + timedelta(minutes=index + 1)
            row.created_at = row.updated_at = created
            slot = index % 6
            if slot in (4, 5):
                row.review_pending = slot == 4
                row.deleted_at = row.updated_at = created + timedelta(seconds=10)
                continue
            voters = users[:slot % 3]
            row.likes = len(voters)
            if voters:
                row.updated_at = created + timedelta(seconds=1)
            for user in voters:
                db.add(UserLike(user_id=user.id, meme_id=row.id, created_at=row.updated_at))


def _isolate_postgres(project_dir: Path, monkeypatch) -> None:
    # libpq also reads options absent from the URL, including client encoding
    # and server selection. Keep the private NAIWA_DB_* address on repeat builds.
    for key in tuple(os.environ):
        if key.startswith("PG") or key in ("NAIWA_PRODUCTION", "NAIWA_DB_SSLMODE", "NAIWA_DB_SSLROOTCERT"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("PGPASSFILE", str(project_dir / "unused.pgpass"))


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Guard local_postgres even if a test requests it before gallery."""
    monkeypatch.setattr(database, "PROJECT", tmp_path)
    with TemporaryDirectory(dir=tmp_path) as folder:
        if os.getenv("NAIWA_TEST_POSTGRES") == "1":
            _isolate_postgres(Path(folder), monkeypatch)
        yield Path(folder)


def verify_private_postgres(request, monkeypatch) -> None:
    """Validate the private server before store() opens its own connections."""
    project_dir = request.getfixturevalue("project")
    _isolate_postgres(project_dir, monkeypatch)
    cluster = request.getfixturevalue("local_postgres")
    try:
        if cluster.url != database.database_url() or not Path(cluster.url.host or "").is_absolute():
            raise RuntimeError("Expected the fixture's private PostgreSQL socket")
        with cluster.connect() as conn:
            local, directory = conn.exec_driver_sql(
                "SELECT inet_server_addr() IS NULL AND current_setting('listen_addresses') = '', "
                "current_setting('data_directory')"
            ).one()
        if not local or Path(directory).resolve() != (project_dir / "cluster").resolve():
            raise RuntimeError("Expected the fixture's private PostgreSQL cluster")
    finally:
        # store() opens its own engines. Release the idle bootstrap connection now.
        cluster.dispose()


@pytest.fixture
def gallery(tmp_path, monkeypatch, request):
    """Opt in per test. Import local_postgres and project alongside this fixture."""
    if os.getenv("NAIWA_TEST_POSTGRES") != "1":
        monkeypatch.setattr(database, "PROJECT", tmp_path)

    @contextmanager
    def build(*, seed: int, size: int = 6, mode: Mode = "metadata") -> Iterator[tuple[Path, Engine]]:
        if type(seed) is not int or type(size) is not int or not 1 <= size <= 24:
            raise ValueError("Expected an integer seed and 1–24 items")
        if mode not in ("metadata", "media"):
            raise ValueError("Expected metadata or media mode")
        if os.getenv("NAIWA_TEST_POSTGRES") == "1":
            verify_private_postgres(request, monkeypatch)
        with TemporaryDirectory(dir=tmp_path) as folder, store(Path(folder) / "db") as engine:
            root = Path(folder) / "media"
            root.mkdir()
            _populate(root, engine, seed, size, mode)
            yield root, engine

    return build
