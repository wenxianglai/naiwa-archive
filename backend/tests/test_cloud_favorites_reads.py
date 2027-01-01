"""Favorites must page by the member's vote time without per-item reads."""
from datetime import timedelta
import os

from sqlalchemy import event, select, update
from sqlalchemy.orm import Session

from app.models import ArchiveItem, User, UserLike
from app.schemas.archive import PageQuery
from app.services.archive import Archive
from tests.cloud_support.gallery import EPOCH, gallery as gallery, local_postgres as local_postgres, project as project


def read_page(engine, root, user_id, query, offset):
    operations = []

    def record(conn, cursor, statement, parameters, context, executemany):
        operations.append(statement.split(None, 1)[0].upper())

    # A fresh identity map on every page, with no setup or authentication in the trace.
    with Session(engine) as db:
        event.listen(engine, "after_cursor_execute", record)
        try:
            page = Archive(db, root, user_id).favorites(query)
        finally:
            event.remove(engine, "after_cursor_execute", record)
    detail = f"{user_id=} limit={query.limit} {offset=} statements={len(operations)}"
    assert set(operations) <= {"SELECT", "WITH"}, detail
    assert len(operations) == (2 if offset else 1), detail
    return page


def test_favorites_order_visibility_and_bounded_reads(gallery, tmp_path, monkeypatch, request):
    # Clear inherited libpq options before gallery sets up its private socket and password file.
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in tuple(os.environ):
        if key.startswith(("PG", "NAIWA_")) and key != "NAIWA_TEST_POSTGRES":
            monkeypatch.delenv(key)
    if os.getenv("NAIWA_TEST_POSTGRES") == "1":
        # Release the bootstrap pool before the fixture stops the server, even on failure.
        server = request.getfixturevalue("local_postgres")
        request.addfinalizer(server.dispose)

    with gallery(seed=17, size=24) as (root, engine):
        with Session(engine) as db, db.begin():
            a, b = db.scalars(select(User.id).order_by(User.id))
            metadata = {item.id: (item.tag, item.series) for item in db.scalars(select(ArchiveItem))}
            # Add exclusive votes to the gallery's shared votes on 3, 9, 15 and 21.
            for user_id, extra in ((a, (7, 10, 13, 16, 19)), (b, (1, 4, 22))):
                member = Archive(db, root, user_id)
                for item_id in extra:
                    member.set_like(item_id, True)

            tied = EPOCH + timedelta(days=1)
            db.execute(update(UserLike).values(created_at=tied))
            db.get_one(UserLike, (a, 3)).created_at = tied + timedelta(seconds=1)
            db.get_one(UserLike, (a, 21)).created_at = tied - timedelta(seconds=1)
            db.get_one(UserLike, (b, 1)).created_at = tied + timedelta(seconds=2)
            db.get_one(ArchiveItem, 9).deleted_at = tied + timedelta(seconds=3)

        # Ten of A's visible votes tie. One limit fills the final page, the other does not.
        for user_id, expected in (
            (a, [3, 20, 19, 16, 15, 14, 13, 10, 8, 7, 2, 21]),
            (b, [1, 22, 21, 15, 4, 3]),
        ):
            for limit in (3, 5):
                cursor = None
                for offset in range(0, len(expected), limit):
                    query = PageQuery(limit=limit, cursor=cursor)
                    page = read_page(engine, root, user_id, query, offset)
                    batch = expected[offset:offset + limit]
                    assert page.total == len(expected)
                    assert [item.id for item in page.data] == page.liked_ids == batch
                    assert [(item.tag, item.series) for item in page.data] == [metadata[i] for i in batch]
                    cursor = page.next_cursor
                    if offset + limit < len(expected):
                        assert cursor
                assert cursor is None
