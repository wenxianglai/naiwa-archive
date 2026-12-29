"""脚本在文件落盘前后中断，重试都只会产生一份待审核文件。"""
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from scripts.inbox_files import move_without_overwrite
from app.models import ArchiveItem
from scripts.export_contract import DOCS
from scripts.import_images import run
from app.services.ingest import Metadata
from tests.stores import store


@pytest.mark.parametrize("point", ["before", "after"])
def test_interrupted_cli_recovers_on_retry(tmp_path, point):
    root = tmp_path / "media"
    source = tmp_path / "source"
    source.mkdir()
    raw = (DOCS / "mock/images/1.jpg").read_bytes()
    (source / "1.jpg").write_bytes(raw)
    with store(root) as engine:
        def interrupt(*args):
            if point == "after":
                move_without_overwrite(*args)
            raise KeyboardInterrupt

        with patch("admin.inbox.move_without_overwrite", interrupt), pytest.raises(KeyboardInterrupt):
            run(source, root, Metadata(), None, False, engine=engine)
        assert run(source, root, Metadata(), None, False, engine=engine) == 0
        with Session(engine) as db:
            assert db.scalar(select(ArchiveItem.id)) is None
        queued, = (tmp_path / "inbox").glob("*.jpg")
        assert queued.read_bytes() == (source / "1.jpg").read_bytes() == raw
