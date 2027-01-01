"""脚本在文件落盘前后中断，重试都只会产生一份待审核文件。"""
from hashlib import sha256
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
@pytest.mark.parametrize("existing", [False, True])
def test_interrupted_cli_recovers_on_retry(tmp_path, point, existing):
    root = tmp_path / "media"
    source = tmp_path / "source"
    source.mkdir()
    raw = (DOCS / "mock/images/1.jpg").read_bytes()
    (source / "1.jpg").write_bytes(raw)
    draft = tmp_path / "inbox/.drafts" / f"{sha256(raw).hexdigest()}.json"
    if existing:
        draft.parent.mkdir(parents=True)
        draft.write_bytes(b'{"name":"earlier"}')
    with store(root) as engine:
        def interrupt(*args):
            if point == "after":
                move_without_overwrite(*args)
            raise KeyboardInterrupt

        with patch("admin.inbox.move_without_overwrite", interrupt), pytest.raises(KeyboardInterrupt):
            run(source, root, Metadata(name="new"), None, False, engine=engine)
        if point == "after":
            assert Metadata.model_validate_json(draft.read_bytes()).name == "new"
        elif existing:
            assert Metadata.model_validate_json(draft.read_bytes()).name == "earlier"
        else:
            assert not draft.exists()
        assert run(source, root, Metadata(name="retry"), None, False, engine=engine) == 0
        assert Metadata.model_validate_json(draft.read_bytes()).name == ("new" if point == "after" else "retry")
        with Session(engine) as db:
            assert db.scalar(select(ArchiveItem.id)) is None
        queued, = (tmp_path / "inbox").glob("*.jpg")
        assert queued.read_bytes() == (source / "1.jpg").read_bytes() == raw
