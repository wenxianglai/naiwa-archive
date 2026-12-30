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
