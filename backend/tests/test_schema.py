from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ArchiveItem, Avatar, Series, Tag, User
from app.services.ingest import Metadata, _store_approved as ingest
from scripts.export_contract import DOCS
from tests.stores import store


def test_users_can_share_name_and_avatar(tmp_path):
    with store(tmp_path) as engine, Session(engine) as db, db.begin():
        avatar = Avatar(name="大笑", filename="1.png")
        db.add(avatar)
        db.flush()
        users = [User(username="小蛙", avatar_id=avatar.id, password_hash="fixture") for _ in range(2)]
        db.add_all(users)
        db.flush()
        assert [user.id for user in users] == [1, 2]


def test_concurrent_import_and_label_reuse(tmp_path):
    with store(tmp_path) as engine:
        def upload(name):
            raw = (DOCS / "mock/images" / name).read_bytes()
            return ingest(raw, Metadata(tag=["笑", "经典"], series="同系列"), tmp_path, engine)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(upload, ["1.jpg", "2.png"] * 2))
        assert sorted(r.status for r in results) == ["duplicate"] * 2 + ["imported"] * 2
        with Session(engine) as db:
            assert len(db.scalars(select(Tag)).all()) == 2
            assert len(db.scalars(select(Series)).all()) == 1
            assert [m.tag for m in db.scalars(select(ArchiveItem))] == [["笑", "经典"]] * 2
