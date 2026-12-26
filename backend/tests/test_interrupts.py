"""Exercise actual CLI process interruptions on both sides of COMMIT."""
import os
from pathlib import Path
import signal
import subprocess
import sys

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ArchiveItem
from scripts.export_contract import DOCS
from scripts.import_images import run
from app.services.ingest import Metadata
from tests.stores import store

CHILD = """
import os, signal, sys
from pathlib import Path
from sqlalchemy import event
from sqlalchemy.orm import Session
from app.database import fixture_database, database
from scripts import import_images
from app.services import ingest

root = Path(sys.argv[1])
engine = database() if os.getenv('NAIWA_TEST_POSTGRES') == '1' else fixture_database(root)
if engine.dialect.name == 'postgresql':
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT current_schema()').scalar() == os.environ['NAIWA_CHILD_SCHEMA']
import_images.database = lambda: engine
import_images.storage_root = lambda: root
if sys.argv[2] == 'after_commit':
    event.listen(Session, 'after_commit', lambda db: os.kill(os.getpid(), signal.SIGINT))
else:
    publish = ingest.publish
    def terminate(*args):
        publish(*args)
        os.kill(os.getpid(), signal.SIGKILL)
    ingest.publish = terminate
sys.argv = ['import_images', sys.argv[3]]
sys.exit(import_images.main())
"""


@pytest.mark.skipif(os.name != "posix", reason="POSIX process signals")
@pytest.mark.parametrize("point", ["after_commit", "before_commit"])
def test_interrupted_cli_recovers_on_retry(tmp_path, point):
    root = tmp_path / "media"
    source = tmp_path / "source"
    source.mkdir()
    raw = (DOCS / "mock/images/1.jpg").read_bytes()
    (source / "1.jpg").write_bytes(raw)
    with store(root) as engine:
        env = dict(os.environ)
        if engine.dialect.name == "postgresql":
            with engine.connect() as conn:
                schema = conn.exec_driver_sql("SELECT current_schema()").scalar()
                assert schema.startswith("naiwa_test_")
                env["NAIWA_CHILD_SCHEMA"] = schema
                env["PGOPTIONS"] = "-csearch_path=" + schema
        child = subprocess.run([sys.executable, "-c", CHILD, str(root), point, str(source)],
                               cwd=Path(__file__).resolve().parents[1], env=env, timeout=30)
        assert child.returncode == (130 if point == "after_commit" else -signal.Signals["SIGKILL"])
        with Session(engine) as db:
            assert bool(db.scalar(select(ArchiveItem.id))) == (point == "after_commit")
        assert run(source, root, Metadata(), None, False, engine=engine) == 0
        with Session(engine) as db:
            row = db.scalars(select(ArchiveItem)).one()
            assert (root / row.media_key("original")).read_bytes() == raw
            assert all((root / row.media_key(size)).is_file() for size in ("320", "640"))
        assert (source / "1.jpg").read_bytes() == raw
