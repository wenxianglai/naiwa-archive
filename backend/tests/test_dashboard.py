import asyncio
import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from fastapi import FastAPI
from httpx import AsyncClient, ASGITransport
from PIL import Image
import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from admin.server import create_app
from app.main import create_app as public
from app.models import ArchiveItem as Item, User, UserLike
from app.services.ingest import Metadata, ingest
from scripts.inbox_files import review_lock
from tests.stores import store
from tests.auth_helpers import PASSWORD, signup

ORIGIN = "http://127.0.0.1:8765"
WRITE_HEADERS = {"X-Naiwa-Admin": "1", "Origin": ORIGIN}


def _undo_body(*entries):
    tokens = {entry["digest"]: entry["undo_token"] for entry in entries}
    return {"digests": list(tokens), "undo_tokens": tokens}


def _picture(tag: int, size=(48, 36)) -> bytes:
    """A small, distinct, valid PNG. Content doesn't matter outside the similarity tests."""
    color = ((tag * 40) % 256, (tag * 90) % 256, (tag * 150) % 256)
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def _gradient(invert: bool, size=(64, 48), quality=90) -> bytes:
    """A smooth diagonal gradient. Inverting it flips every dHash bit; recompressing it barely moves any."""
    width, height = size
    values = [255 - ((x * 3 + y * 5) % 256) if invert else (x * 3 + y * 5) % 256
              for y in range(height) for x in range(width)]
    image = Image.new("L", size)
    image.putdata(values)
    buf = BytesIO()
    image.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _noise(seed: int) -> bytes:
    """A picture that looks like no other one. The pictures of one colour all have the same dHash."""
    image = Image.new("L", (9, 8))
    image.putdata([Random(seed * 1000 + place).randrange(256) for place in range(72)])
    buf = BytesIO()
    image.resize((72, 64), Image.Resampling.NEAREST).convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def _local_noon(days_ago: int) -> datetime:
    local = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    return (local - timedelta(days=days_ago)).astimezone(timezone.utc)


class _AdminCase(IsolatedAsyncioTestCase):
    """An admin client plus a public-API client, for overview and users scenarios."""

    async def asyncSetUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.root = tmp / "storage"
        self.inbox = tmp / "inbox"
        self.engine = self.enterContext(store(self.root))
        admin_app = create_app(self.root, engine=self.engine, inbox=self.inbox)
        self.admin = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=admin_app), base_url=ORIGIN, headers=WRITE_HEADERS))
        api_app = public(self.root, engine=self.engine)
        await self.enterAsyncContext(api_app.router.lifespan_context(api_app))
        self.api = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=api_app), base_url="http://localhost/api/v1/"))

    def ingest_picture(self, tag: int) -> int:
        item_id = ingest(_picture(tag), Metadata(), self.root, self.engine).id
        assert item_id is not None
        return item_id

    async def trash(self, item_id: int) -> None:
        items = {row["id"]: row for row in (await self.admin.get("/library")).json()["items"]}
        row = items[item_id]
        body = {"action": "trash", "rows": [{"id": item_id, "digest": row["digest"],
                "previous": {"tag": row["tag"], "series": row["series"]}}]}
        assert (await self.admin.post("/batch", json=body)).status_code == 200


class TestOverview(_AdminCase):
    async def test_empty_library(self):
        data = (await self.admin.get("/overview")).json()
        assert len(data["days"]) == 14
        assert all(day == {"date": day["date"], "likes": 0, "pictures": 0, "users": 0} for day in data["days"])
        assert data["totals"] == {"pictures": 0, "likes": 0, "users": 0}
        assert data["users_this_month"] == 0
        assert data["popular"] == []
        assert data["changes"] == []

    async def test_fourteen_days_in_order_and_todays_picture(self):
        self.ingest_picture(1)
        data = (await self.admin.get("/overview")).json()
        days = data["days"]
        assert len(days) == 14
        today = date.today()
        expected = [(today - timedelta(days=offset)).isoformat() for offset in range(13, -1, -1)]
        assert [day["date"] for day in days] == expected
        assert days[-1]["date"] == today.isoformat()
        assert days[-1]["pictures"] == 1
        assert sum(day["pictures"] for day in days[:-1]) == 0

    async def test_like_two_days_ago_lands_on_that_day(self):
        item_id = self.ingest_picture(1)
        user = (await signup(self.api, username="user_" + str(item_id)))["data"]["id"]
        assert (await self.api.put(f"memes/{item_id}/like")).status_code == 200
        with Session(self.engine) as db, db.begin():
            like = db.get_one(UserLike, (user, item_id))
            like.created_at = _local_noon(2)
        data = (await self.admin.get("/overview")).json()
        likes = [day["likes"] for day in data["days"]]
        assert likes[-3] == 1
        assert sum(likes) == 1

    async def test_takedown_leaves_totals_and_appears_in_changes(self):
        kept = self.ingest_picture(1)
        gone = self.ingest_picture(2)
        await signup(self.api, username="alice")
        for item_id in (kept, gone):
            assert (await self.api.put(f"memes/{item_id}/like")).status_code == 200
        await self.trash(gone)
        data = (await self.admin.get("/overview")).json()
        assert data["totals"] == {"pictures": 1, "likes": 1, "users": 1}
        assert data["days"][-1] == {"date": date.today().isoformat(), "pictures": 1, "likes": 1, "users": 1}
        assert gone not in [p["id"] for p in data["popular"]]
        removed = [c for c in data["changes"] if c["id"] == gone and c["action"] == "removed"]
        assert len(removed) == 1
        assert datetime.fromisoformat(removed[0]["at"]).tzinfo is not None

    async def test_totals_likes_counts_item_likes_not_userlike_rows(self):
        # pg_0003-style data: a picture whose `likes` counter outruns its UserLike rows.
        item_id = self.ingest_picture(1)
        with Session(self.engine) as db, db.begin():
            db.get_one(Item, item_id).likes = 50
        data = (await self.admin.get("/overview")).json()
        assert data["totals"]["likes"] == 50

    async def test_users_this_month_excludes_older_and_deleted_accounts(self):
        older = (await signup(self.api, username="older"))["data"]["id"]
        await signup(self.api, username="recent")
        deleted = (await signup(self.api, username="deleted"))["data"]["id"]
        with Session(self.engine) as db, db.begin():
            db.get_one(User, older).created_at = _local_noon(35)
            db.get_one(User, deleted).deleted_at = datetime.now(timezone.utc)
        data = (await self.admin.get("/overview")).json()
        assert data["totals"]["users"] == 2
        assert data["users_this_month"] == 1
        assert sum(day["users"] for day in data["days"]) == 1

    async def test_popular_and_library_keep_one_row_per_picture_and_tag_order(self):
        ids = [self.ingest_picture(i) for i in range(5)]
        metadata = Metadata(tag=["大笑", "经典"], series="黑板前")
        newest = ingest(_picture(5), metadata, self.root, self.engine).id
        items = (await self.admin.get("/library")).json()["items"]
        popular = (await self.admin.get("/overview")).json()["popular"]
        assert [item["id"] for item in items] == [newest, *reversed(ids)]
        assert popular == items[:5]
        assert popular[0]["tag"] == ["大笑", "经典"]
        assert popular[0]["series"] == "黑板前"

    async def test_name_reaches_popular_and_changes(self):
        named = ingest(_picture(1), Metadata(name="超能奶蛙"), self.root, self.engine).id
        unnamed = self.ingest_picture(2)
        data = (await self.admin.get("/overview")).json()
        popular = {picture["id"]: picture["name"] for picture in data["popular"]}
        assert popular[named] == "超能奶蛙"
        assert popular[unnamed] is None
        changes = {change["id"]: change["name"] for change in data["changes"]}
        assert changes[named] == "超能奶蛙"
        assert changes[unnamed] is None


class TestUsers(_AdminCase):
    async def test_user_views_with_admin_column_grants(self):
        created = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with Session(self.engine) as db, db.begin():
            user = User(username="小蛙", password_hash="!", created_at=created)
            db.add(user)
            db.flush()
            user_id = user.id

        if self.engine.dialect.name == "sqlite":
            allowed = {"id", "username", "avatar_id", "created_at", "deleted_at", "last_login_at", "restrictions", "custom_avatar"}

            def authorize(action, table, column, database, source):
                if action == sqlite3.SQLITE_READ and table == "users" and column not in allowed:
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            @event.listens_for(self.engine, "checkout")
            def restrict(connection, record, proxy):
                connection.set_authorizer(authorize)

        with self.subTest("用户列表"):
            (listed,) = (await self.admin.get("/users")).json()
            assert datetime.fromisoformat(listed.pop("created_at")) == created
            assert listed == {
                "id": user_id, "username": "小蛙", "avatar_id": None, "likes": 0,
                "last_login_at": None, "restrictions": [], "has_custom_avatar": False,
            }
        with self.subTest("用户点赞"):
            assert (await self.admin.get(f"/users/{user_id}/likes")).json() == []

    async def test_order_counts_deletion_and_likes(self):
        p1 = self.ingest_picture(1)
        p2 = self.ingest_picture(2)
        alice = (await signup(self.api, username="alice"))["data"]["id"]
        assert (await self.api.put(f"memes/{p1}/like")).status_code == 200
        assert (await self.api.put(f"memes/{p2}/like")).status_code == 200
        bob = (await signup(self.api, username="bob"))["data"]["id"]
        assert (await self.api.put(f"memes/{p1}/like")).status_code == 200
        carol = (await signup(self.api, username="carol"))["data"]["id"]
        with Session(self.engine) as db, db.begin():
            db.get_one(User, carol).deleted_at = datetime.now(timezone.utc)

        users = (await self.admin.get("/users")).json()
        ids = [u["id"] for u in users]
        assert carol not in ids
        assert ids.index(bob) < ids.index(alice)
        by_id = {u["id"]: u for u in users}
        assert by_id[alice]["likes"] == 2
        assert by_id[bob]["likes"] == 1

        likes = await self.admin.get(f"/users/{alice}/likes")
        assert likes.json() == [p2, p1]
        assert (await self.admin.get(f"/users/{carol}/likes")).status_code == 404
        assert (await self.admin.get("/users/999999/likes")).status_code == 404

        # Likes only count pictures that are still shown.
        await self.trash(p2)
        by_id = {u["id"]: u for u in (await self.admin.get("/users")).json()}
        assert by_id[alice]["likes"] == 1
        assert (await self.admin.get(f"/users/{alice}/likes")).json() == [p1]

    async def test_only_the_visitor_can_delete_the_account(self):
        picture = self.ingest_picture(1)
        bob = (await signup(self.api, username="bob"))["data"]["id"]
        assert (await self.api.put(f"memes/{picture}/like")).status_code == 200
        alice = (await signup(self.api, username="alice"))["data"]["id"]
        assert (await self.api.put(f"memes/{picture}/like")).status_code == 200

        async def seen():
            users = [user["id"] for user in (await self.admin.get("/users")).json()]
            likes = (await self.admin.get("/overview")).json()["totals"]["likes"]
            return users, likes, [action["user"] for action in (await self.admin.get("/activity")).json()]

        assert (await self.admin.delete(f"/users/{alice}")).status_code == 404
        assert await seen() == ([alice, bob], 2, [bob, alice])
        assert (await self.api.get("me")).status_code == 200

        for password, status in ((PASSWORD + "!", 401), (PASSWORD, 200)):
            answer = await self.api.request("DELETE", "me", json={"current_password": password})
            assert answer.status_code == status
        assert await seen() == ([bob], 1, [bob])
        assert (await self.api.get("me")).status_code == 401


class TestActivity(_AdminCase):
    async def test_twelve_weeks_of_likes_with_the_newest_last(self):
        pictures = [self.ingest_picture(number) for number in range(4)]
        user = (await signup(self.api, username="alice"))["data"]["id"]
        for picture, days_ago in zip(pictures, (0, 84, 83, 5)):
            assert (await self.api.put(f"memes/{picture}/like")).status_code == 200
            with Session(self.engine) as db, db.begin():
                db.get_one(UserLike, (user, picture)).created_at = _local_noon(days_ago)
        today, too_old, oldest, taken_down = pictures
        await self.trash(taken_down)

        actions = (await self.admin.get("/activity")).json()
        assert [action["picture"] for action in actions] == [oldest, today]
        assert {(action["user"], action["kind"]) for action in actions} == {(user, "like")}
        assert [datetime.fromisoformat(action["at"]) for action in actions] == [_local_noon(83), _local_noon(0)]


class TestInbox(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.root = tmp / "storage"
        self.inbox = tmp / "inbox"
        self.engine = self.enterContext(store(self.root))
        admin_app = create_app(self.root, engine=self.engine, inbox=self.inbox)
        self.admin = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=admin_app), base_url=ORIGIN, headers=WRITE_HEADERS))

    def drop(self, name: str, raw: bytes, *, rejected: str | None = None) -> Path:
        folder = self.inbox if rejected is None else self.inbox / "退回" / rejected
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(raw)
        return path

    def entry(self, pictures: list[dict], name: str) -> dict:
        return next(p for p in pictures if p["name"] == name)

    async def inspect_and_import(self, raw: bytes) -> dict:
        return ingest(raw, Metadata(), self.root, self.engine).model_dump()

    async def test_bulk_accept_checks_for_new_duplicates_at_submission(self):
        raw = _picture(1)
        self.drop("a.png", raw)
        row = (await self.admin.get("/inbox")).json()["pictures"][0]
        assert row["similar"] is None
        other = await self.inspect_and_import(_picture(2))
        path = f"/inbox/{row['digest']}/accept?bulk=true"
        assert (await self.admin.post(path, json={})).status_code == 409
        assert (await self.admin.post(path + f"&expected_similar={other['id']}", json={})).status_code == 200

    async def test_bulk_accept_requires_current_queue_twin(self):
        self.drop("a.png", _picture(1))
        self.drop("b.png", _picture(2))
        a, b = (row["digest"] for row in (await self.queue()).values())
        self.answer({"digest": a, "answer": "yes"}, {"digest": b, "answer": "yes", "copy_of": a})
        path = f"/inbox/{b}/accept?bulk=true"
        assert (await self.admin.post(path, json={})).status_code == 409
        assert (await self.admin.post(path + f"&expected_twin={a}", json={})).status_code == 200

    async def test_batch_undo_only_reopens_files_moved_by_this_rejection(self):
        raw = _picture(1)
        self.drop("a.png", raw)
        old = self.drop("a.png", raw, rejected="重复了")
        other = self.drop("other.png", raw, rejected="太模糊")
        path = f"/inbox/{sha256(raw).hexdigest()}"
        reject = dict(reason="重复了", waiting_only=True)
        first = (await self.admin.put(path, json=reject)).json()
        undo = dict(reason=None, expected_reason="重复了", undo_token=first["undo_token"])
        assert (await self.admin.put(path, json=undo)).status_code == 200
        assert old.read_bytes() == other.read_bytes() == raw
        assert len(list(self.inbox.glob("*.png"))) == 1
        second = (await self.admin.put(path, json=reject)).json()
        assert (await self.admin.put(path, json=undo)).status_code == 409
        assert (await self.admin.put(path, json={**undo, "undo_token": second["undo_token"]})).status_code == 200
        assert old.is_file() and other.is_file()

    async def test_batch_triage_does_not_overwrite_newer_decisions(self):
        self.drop("a.png", _picture(1))
        row = (await self.admin.get("/inbox")).json()["pictures"][0]
        assert row["width"] > 0 and row["height"] > 0 and row["imported_at"] > 0
        path = f"/inbox/{row['digest']}"
        result = await self.admin.put(path, json=dict(reason="太模糊", waiting_only=True))
        assert result.status_code == 200
        undo = dict(reason=None, undo_token=result.json()["undo_token"])
        assert (await self.admin.put(path, json=dict(reason="重复了", waiting_only=True))).status_code == 409
        assert (await self.admin.put(path, json=dict(**undo, expected_reason="重复了"))).status_code == 409
        assert (await self.admin.put(path, json=dict(**undo, expected_reason="太模糊"))).status_code == 200

    async def test_waiting_then_accepted_after_import(self):
        raw = _picture(1)
        self.drop("a.jpg", raw)
        listing = (await self.admin.get("/inbox")).json()
        assert listing["folder"] == str(self.inbox)
        entry = self.entry(listing["pictures"], "a.jpg")
        assert entry["state"] == "waiting" and entry["meme"] is None and entry["reason"] is None

        imported = await self.inspect_and_import(raw)
        entry = self.entry((await self.admin.get("/inbox")).json()["pictures"], "a.jpg")
        assert entry["state"] == "accepted" and entry["meme"] == imported["id"]

    async def test_accepted_picture_has_the_name_of_the_library(self):
        raw = _picture(1)
        self.drop("a.jpg", raw)
        waiting = self.entry((await self.admin.get("/inbox")).json()["pictures"], "a.jpg")
        assert waiting["title"] is None
        ingest(raw, Metadata(name="超能奶蛙"), self.root, self.engine)
        accepted = self.entry((await self.admin.get("/inbox")).json()["pictures"], "a.jpg")
        assert (accepted["state"], accepted["title"]) == ("accepted", "超能奶蛙")

    async def test_stale_review_cannot_publish_a_rejected_picture(self):
        raw = _picture(1)
        self.drop("a.png", raw)
        digest = sha256(raw).hexdigest()
        path = f"/inbox/{digest}"
        assert (await self.admin.put(path, json={"reason": "不合适"})).status_code == 200
        assert (await self.admin.post(path + "/accept", json={})).status_code == 409
        assert not (await self.admin.get("/library")).json()["items"]
        assert (await self.admin.put(path, json={"reason": None})).status_code == 200
        assert (await self.admin.post(path + "/accept", json={"name": "通过"})).status_code == 200
        assert (await self.admin.post(path + "/accept", json={})).status_code == 409
        assert (await self.admin.put(path, json={"reason": "不合适"})).status_code == 409
        assert (await self.admin.get("/library")).json()["items"][0]["name"] == "通过"

    async def test_batch_rechecks_each_picture_after_another_window_rejects_one(self):
        for n in range(3):
            self.drop(f"{n}.png", _picture(n))
        pictures = (await self.admin.get("/inbox")).json()["pictures"]
        paths = [f"/inbox/{entry['digest']}" for entry in pictures]
        assert (await self.admin.post(paths[0] + "/accept", json={})).status_code == 200
        assert (await self.admin.put(paths[1], json={"reason": "带广告"})).status_code == 200
        assert (await self.admin.post(paths[1] + "/accept", json={})).status_code == 409
        assert (await self.admin.post(paths[2] + "/accept", json={})).status_code == 200
        assert [p["state"] for p in (await self.admin.get("/inbox")).json()["pictures"]] == [
            "accepted", "rejected", "accepted"]

    async def test_separate_admin_instances_cannot_accept_and_reject_together(self):
        raw = _picture(1)
        self.drop("a.png", raw)
        path = f"/inbox/{sha256(raw).hexdigest()}"
        app = create_app(self.root, engine=self.engine, inbox=self.inbox)
        other = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers=WRITE_HEADERS))
        started, competing, release = Event(), Event(), Event()

        from app.services.ingest import prepare

        def pause_before_commit(*args):
            started.set()
            assert release.wait(10)
            return prepare(*args)

        def observe_lock(folder):
            if started.is_set():
                competing.set()
            return review_lock(folder)

        with patch("app.services.ingest.prepare", pause_before_commit), patch("admin.inbox.review_lock", observe_lock):
            accepted = asyncio.create_task(self.admin.post(path + "/accept", json={}))
            assert await asyncio.to_thread(started.wait, 5)
            rejected = asyncio.create_task(other.put(path, json={"reason": "不合适"}))
            try:
                attempted = await asyncio.to_thread(competing.wait, 3)
            finally:
                release.set()
            assert (await accepted).status_code == 200
            assert (await rejected).status_code == 409
            assert attempted
        assert (self.inbox / "a.png").read_bytes() == raw

    async def test_stale_accept_refreshes_the_cached_digest(self):
        before, after = _picture(1), _picture(2)
        size = max(len(before), len(after))
        path = self.drop("changed.png", before.ljust(size, b"\0"))
        old = (await self.queue())["changed.png"]["digest"]
        stat = path.stat()
        path.write_bytes(after.ljust(size, b"\0"))
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert (await self.admin.post(f"/inbox/{old}/accept", json={})).status_code == 409
        assert (await self.queue())["changed.png"]["digest"] == sha256(path.read_bytes()).hexdigest()

    async def test_status_counts_only_true_waiting(self):
        raw = _picture(1)
        self.drop("a.jpg", raw)
        self.drop("b.jpg", _picture(2))
        assert (await self.admin.get("/status")).json()["waiting"] == 2
        await self.inspect_and_import(raw)
        assert (await self.admin.get("/status")).json()["waiting"] == 1

    async def test_review_pages_approved_images_without_decoding_the_history(self):
        with Session(self.engine) as db, db.begin():
            for n in range(1, 44):
                raw = _picture(n)
                self.drop(f"{n}.png", raw)
                db.add(Item(id=n, name=f"通过第{n}张", sha256=sha256(raw).hexdigest(),
                            width=48, height=36, extension="png", file_size=len(raw)))
        self.drop("copy.png", _picture(1))
        self.drop("old.png", _picture(44), rejected="太模糊")
        focus = sha256(_picture(34)).hexdigest()
        with patch("admin.inbox.inspect_picture", side_effect=AssertionError("不应解码历史图片")):
            review = (await self.admin.get(f"/inbox?review=true&focus={focus}")).json()
            assert review["accepted_total"] == 43 and review["focus_accepted"]
            assert [p["state"] for p in review["pictures"]] == ["rejected"]
            for page, start, end in [(0, 1, 10), (1, 11, 20), (2, 21, 30), (4, 41, 43), (10, 41, 43)]:
                data = (await self.admin.get(f"/inbox?accepted_page={page}")).json()
                assert data["offset"] == start - 1 and data["total"] == 43
                assert [p["meme"] for p in data["pictures"]] == list(range(start, end + 1))
            direct = (await self.admin.get(f"/inbox?accepted_page=0&focus={focus}")).json()
            assert direct["offset"] == 30 and direct["pictures"][3]["digest"] == focus
            assert (await self.admin.get(f"/inbox/{focus}/image")).content == _picture(34)
            for query in ["nw-000034", "通过第34张", "34.png"]:
                data = (await self.admin.get("/inbox", params={"accepted_page": 0, "q": query})).json()
                assert data["total"] == 1 and data["accepted_total"] == 43
                assert data["pictures"][0]["digest"] == focus
            assert (await self.admin.get("/inbox?accepted_page=0&q=missing")).json()["pictures"] == []

    async def test_review_still_includes_pending_filter_and_duplicate_data(self):
        original = _gradient(False)
        ingest(original, Metadata(tag=["开心"], series="日常"), self.root, self.engine)
        self.drop("original.jpg", original)
        self.drop("new.jpg", _gradient(False, quality=60))
        self.drop("other.png", _noise(3))
        data = (await self.admin.get("/inbox?review=true")).json()
        full = (await self.admin.get("/inbox")).json()
        assert data["pictures"] == [p for p in full["pictures"] if p["state"] == "waiting"]
        assert data["accepted_total"] == 1
        for query in ["开心", "日常"]:
            page = (await self.admin.get("/inbox", params={"accepted_page": 0, "q": query})).json()
            assert [p["name"] for p in page["pictures"]] == ["original.jpg"]

    async def test_status_and_overview_skip_rejected_files_and_image_decoding(self):
        accepted = _picture(20)
        ingest(accepted, Metadata(), self.root, self.engine)
        self.drop("0.png", accepted)
        for number in range(10, 0, -1):
            self.drop(f"{number}.png", _picture(number))
        self.drop("copy.png", _picture(1))
        self.drop("old.png", _picture(30), rejected="太模糊")
        with patch("os.scandir", wraps=os.scandir) as scan, patch(
            "admin.inbox.inspect_picture", side_effect=AssertionError("统计和预览不需要解码")
        ):
            assert (await self.admin.get("/status")).json()["waiting"] == 10
            data = (await self.admin.get("/inbox?preview=waiting")).json()
            assert data["total"] == 10 and data["folder"] == str(self.inbox)
            assert [p["name"] for p in data["pictures"]] == [f"{n}.png" for n in range(1, 9)]
            for p in data["pictures"]:
                assert (await self.admin.get(f"/inbox/{p['digest']}/image")).content == _picture(int(p["name"][:-4]))
            assert all("退回" not in str(args[0]) for args, _ in scan.call_args_list)

        # 预览缓存不能让正式审核丢失尺寸、相似提示或退回记录。
        queue = await self.queue()
        assert queue["1.png"]["width"] == 48 and queue["1.png"]["similar"] is not None
        assert queue["old.png"]["state"] == "rejected"

    async def test_overview_checks_duplicates_only_for_the_first_eight(self):
        original = _gradient(False)
        item = ingest(original, Metadata(), self.root, self.engine)
        self.drop("1.jpg", _gradient(False, quality=60))
        for n in range(2, 11):
            self.drop(f"{n}.png", _noise(n))
        self.answer({"digest": sha256(_noise(2)).hexdigest(), "answer": "yes",
                     "copy_of": sha256(original).hexdigest()})
        await self.admin.get("/inbox?preview=waiting")
        data = (await self.admin.get("/inbox?preview=similar")).json()
        assert len(data["pictures"]) == 8 and data["total"] == 10
        assert [p["similar"] for p in data["pictures"][:2]] == [item.id, item.id]

    async def test_previews_reuse_the_listing_and_follow_moves(self):
        files = {f"{i}.png": _picture(i) for i in range(5)}
        for name, raw in files.items():
            self.drop(name, raw)
        queue = await self.queue()
        with patch("os.scandir", wraps=os.scandir) as scan:
            for name, raw in files.items():
                url = f"/inbox/{queue[name]['digest']}/image"
                assert (await self.admin.get(url)).content == raw
            assert not scan.called
        (self.inbox / "0.png").rename(self.inbox / "changed.png")
        url = f"/inbox/{queue['0.png']['digest']}/image"
        assert (await self.admin.get(url)).content == files["0.png"]

    async def test_preview_does_not_serve_replacement_with_same_stat(self):
        before, after = _picture(1), _picture(2)
        size = max(len(before), len(after))
        path = self.drop("a.png", before.ljust(size, b"\0"))
        old = (await self.queue())[path.name]["digest"]
        stat = path.stat()
        path.write_bytes(after.ljust(size, b"\0"))
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert (await self.admin.get(f"/inbox/{old}/image")).status_code == 404
        assert (await self.queue())[path.name]["digest"] == sha256(path.read_bytes()).hexdigest()

    async def test_similarity_reads_originals_only_when_a_picture_waits(self):
        raw = _gradient(False)
        item_id = (await self.inspect_and_import(raw))["id"]
        original = self.root / "original"
        reads = []
        read = Path.read_bytes

        def record(path: Path) -> bytes:
            if path.parent == original:
                reads.append(path)
            return read(path)

        with patch.object(Path, "read_bytes", record):
            assert await self.queue() == {}
            self.drop("accepted.jpg", raw)
            self.drop("rejected.png", _picture(2), rejected="重复了")
            assert [p["state"] for p in (await self.queue()).values()] == ["accepted", "rejected"]
            assert not reads
            self.drop("waiting.jpg", _gradient(False, quality=60))
            assert (await self.queue())["waiting.jpg"]["similar"] == item_id
            assert reads

    async def test_cold_queue_decodes_each_distinct_picture_once(self):
        from admin import inbox
        raw = _gradient(False, size=(83, 61))
        item_id = ingest(raw, Metadata(), self.root, self.engine).id
        self.drop("a.jpg", raw)
        self.drop("b.jpg", raw, rejected="重复了")
        self.drop("c.jpg", _gradient(False, size=(83, 61), quality=65))
        with patch.object(inbox, "_PICTURES", {}), patch.object(inbox, "inspect_picture", wraps=inbox.inspect_picture) as inspect:
            queue = await self.queue()
            assert list(queue) == ["a.jpg", "c.jpg"]
            assert queue["a.jpg"]["state"] == "accepted"
            assert queue["c.jpg"]["similar"] == item_id
            assert (queue["a.jpg"]["width"], queue["a.jpg"]["height"]) == (83, 61)
            assert inspect.call_count == 2
            assert await self.queue() == queue
            assert inspect.call_count == 2

    async def test_parallel_queue_keeps_file_order_and_shares_reads(self):
        from admin import inbox
        self.drop("2.png", _picture(2))
        self.drop("10.png", _picture(10))
        started = Barrier(2, timeout=10)
        read = inbox._fingerprint

        def together(path):
            started.wait()
            return read(path)

        with patch.object(inbox, "_fingerprint", side_effect=together) as reads:
            first, second = await asyncio.gather(self.queue(), self.queue())
        assert list(first) == ["2.png", "10.png"]
        assert first == second
        assert reads.call_count == 2

    async def test_queue_retries_unreadable_picture_without_losing_other_entries(self):
        from admin import inbox
        first = self.drop("a.png", _picture(1))
        self.drop("b.png", _picture(2))
        read = inbox._fingerprint

        def unavailable(path):
            if path == first:
                raise PermissionError
            return read(path)

        with patch.object(inbox, "_fingerprint", unavailable):
            assert list(await self.queue()) == ["b.png"]
        assert list(await self.queue()) == ["a.png", "b.png"]

    async def test_empty_inbox_does_not_read_replaced_originals(self):
        raw = _picture(1)
        item_id = (await self.inspect_and_import(raw))["id"]
        replaced = await self.admin.put(f"/library/{item_id}/image", content=_picture(2), headers={
            "x-previous-digest": sha256(raw).hexdigest(), "content-type": "application/octet-stream"})
        assert replaced.status_code == 200
        with patch("os.scandir", wraps=os.scandir) as scan:
            assert await self.queue() == {}
            assert (await self.admin.get("/status")).json()["waiting"] == 0
            assert all(args[0] != self.root / "original" for args, _ in scan.call_args_list)

    async def test_triage_keeps_every_copy_and_survives_refresh(self):
        raw = _picture(1)
        for name in ("a.png", "b.png"):
            self.drop(name, raw)
        (entry,) = (await self.queue()).values()
        url = f"/inbox/{entry['digest']}"
        for reason, state in (("重复了", "rejected"), (None, "waiting")):
            result = await self.admin.put(url, json={"reason": reason})
            assert result.status_code == 200 and result.json()["state"] == state
            (current,) = (await self.queue()).values()
            assert (current["state"], current["reason"]) == (state, reason)
            folder = self.inbox / "退回" / reason if reason else self.inbox
            assert {p.name: p.read_bytes() for p in folder.glob("*.png")} == {"a.png": raw, "b.png": raw}
            assert (await self.admin.get(url + "/image")).content == raw

    async def test_rejection_reports_a_copy_that_arrives_during_the_move(self):
        raw = _picture(1)
        source = self.drop("a.png", raw)
        rename = Path.rename

        def move(path: Path, target: Path) -> Path:
            moved = rename(path, target)
            if path == source:
                self.drop("b.png", raw)
            return moved

        url = f"/inbox/{sha256(raw).hexdigest()}"
        with patch.object(Path, "rename", move):
            result = await self.admin.put(url, json={"reason": "太模糊"})
        assert result.status_code == 409
        assert (await self.queue())["b.png"]["state"] == "waiting"
        assert (self.inbox / "退回" / "太模糊" / "a.png").read_bytes() == raw

    async def test_rejecting_waiting_files_preserves_earlier_decisions(self):
        raw = _picture(1)
        older = self.drop("earlier.png", raw, rejected="不是奶蛙")
        self.drop("a.png", raw)
        self.drop("b.png", raw)
        url = f"/inbox/{sha256(raw).hexdigest()}"
        response = await self.admin.put(url, json={"reason": "重复了"})
        assert response.status_code == 200
        assert older.read_bytes() == raw
        assert (self.inbox / "退回" / "重复了" / "a.png").read_bytes() == raw
        assert (self.inbox / "退回" / "重复了" / "b.png").read_bytes() == raw
        (current,) = (await self.queue()).values()
        assert current["state"] == response.json()["state"] == "rejected"
        assert current["reason"] == response.json()["reason"] == "不是奶蛙、重复了"
        retry = await self.admin.put(url, json={"reason": "重复了"})
        assert retry.json()["reason"] == current["reason"] and older.exists()
        assert (await self.admin.put(url, json={"reason": None})).status_code == 200
        assert {p.name for p in self.inbox.glob("*.png")} == {"earlier.png", "a.png", "b.png"}

    async def test_rejected_and_restored_move_the_real_file(self):
        raw = _picture(1)
        path = self.drop("a.jpg", raw)
        digest = (await self.admin.post("/inspect", content=raw,
                  headers={"Content-Type": "application/octet-stream"})).json()["digest"]

        rejected = await self.admin.put(f"/inbox/{digest}", json={"reason": "重复了"})
        assert rejected.status_code == 200 and rejected.json()["state"] == "rejected"
        moved = self.inbox / "退回" / "重复了" / "a.jpg"
        assert moved.read_bytes() == raw
        assert not path.exists()

        again = await self.admin.put(f"/inbox/{digest}", json={"reason": "重复了"})
        assert again.status_code == 200 and moved.exists()

        restored = await self.admin.put(f"/inbox/{digest}", json={"reason": None})
        assert restored.status_code == 200 and restored.json()["state"] == "waiting"
        assert path.read_bytes() == raw
        assert not moved.exists()

    async def test_name_conflict_renames_instead_of_losing_either_file(self):
        waiting_raw = _picture(1)
        waiting_path = self.drop("dup.jpg", waiting_raw)
        blocking_raw = _picture(2)
        blocking_path = self.drop("dup.jpg", blocking_raw, rejected="重复了")
        digest = (await self.admin.post("/inspect", content=waiting_raw,
                  headers={"Content-Type": "application/octet-stream"})).json()["digest"]

        response = await self.admin.put(f"/inbox/{digest}", json={"reason": "重复了"})
        assert response.status_code == 200
        entry = response.json()
        assert entry["name"] == f"dup-{digest[:8]}.jpg"
        assert not waiting_path.exists()
        assert blocking_path.read_bytes() == blocking_raw
        moved = self.inbox / "退回" / "重复了" / entry["name"]
        assert moved.read_bytes() == waiting_raw

    async def test_accepted_picture_cannot_be_rejected(self):
        raw = _picture(1)
        self.drop("a.jpg", raw)
        digest = (await self.admin.post("/inspect", content=raw,
                  headers={"Content-Type": "application/octet-stream"})).json()["digest"]
        await self.inspect_and_import(raw)
        response = await self.admin.put(f"/inbox/{digest}", json={"reason": "重复了"})
        assert response.status_code == 409
        assert response.json()["detail"] == "这张图片已经通过了，要下架请到图片页"

    async def test_takedown_moves_approved_picture_to_rejected_queue(self):
        raw = _picture(1)
        self.drop("a.png", raw)
        await self.inspect_and_import(raw)
        digest = sha256(raw).hexdigest()
        response = await self.admin.put(f"/inbox/{digest}", json={"reason": "太模糊", "takedown": True})
        assert response.status_code == 200 and response.json()["state"] == "rejected"
        queue = (await self.admin.get(f"/inbox?review=true&focus={digest}")).json()
        assert queue["accepted_total"] == 0 and not queue["focus_accepted"]
        assert [(p["digest"], p["reason"]) for p in queue["pictures"]] == [(digest, "太模糊")]
        assert not (await self.admin.get("/inbox?accepted_page=0")).json()["pictures"]

    async def test_rejected_picture_that_reaches_the_library_is_accepted(self):
        raw = _picture(1)
        self.drop("a.jpg", raw, rejected="不是奶蛙")
        imported = await self.inspect_and_import(raw)
        entry = self.entry((await self.admin.get("/inbox")).json()["pictures"], "a.jpg")
        assert (entry["state"], entry["meme"], entry["reason"]) == ("accepted", imported["id"], None)
        response = await self.admin.put(f"/inbox/{entry['digest']}", json={"reason": "不是奶蛙", "takedown": True})
        assert response.status_code == 200 and response.json()["state"] == "rejected"
        with Session(self.engine) as db:
            assert db.get_one(Item, imported["id"]).deleted_at is not None
        assert not (await self.admin.get("/inbox?accepted_page=0")).json()["pictures"]

    async def test_moves_at_the_same_moment_keep_both_files(self):
        for number in range(10):  # one pair can pass by luck
            raws = {_picture(2 * number + 1): "重复了", _picture(2 * number + 2): "太模糊"}
            for raw, reason in raws.items():
                self.drop(f"{number}.jpg", raw, rejected=reason)
            answers = await asyncio.gather(*(
                self.admin.put(f"/inbox/{sha256(raw).hexdigest()}", json={"reason": None}) for raw in raws))
            assert [answer.status_code for answer in answers] == [200, 200]
            assert {path.read_bytes() for path in self.inbox.glob(f"{number}*.jpg")} == set(raws)

    async def add(self, name: str, raw: bytes):
        return await self.admin.post("/inbox", params={"name": name}, content=raw,
                                     headers={"Content-Type": "application/octet-stream"})

    async def test_added_picture_waits_once(self):
        raw = _picture(1)
        digest = sha256(raw).hexdigest()
        first = await self.add("新的 1.png", raw)
        assert first.json() == {"digest": digest, "state": "waiting", "added": True,
                                "undo_token": first.json()["undo_token"]}
        again = await self.add("另一个名字.png", raw)
        assert again.json() == {"digest": digest, "state": "waiting", "added": False}
        assert [path.name for path in self.inbox.iterdir() if path.name != ".review.lock"] == ["新的 1.png"]
        assert (self.inbox / "新的 1.png").read_bytes() == raw
        [entry] = (await self.admin.get("/inbox")).json()["pictures"]
        assert (entry["digest"], entry["state"]) == (digest, "waiting")

    async def test_changed_upload_cannot_consume_the_preflight_receipt(self):
        raw = _picture(1)
        params = {"name": "test.png", "expected_digest": sha256(raw).hexdigest(), "operation_id": "retry"}
        headers = {"Content-Type": "application/octet-stream"}
        changed = await self.admin.post("/inbox", params=params, content=_picture(2), headers=headers)
        assert changed.status_code == 409
        assert not list(self.inbox.glob("*.png"))
        saved = await self.admin.post("/inbox", params=params, content=raw, headers=headers)
        assert saved.status_code == 200 and saved.json()["added"]
        assert saved.json()["digest"] == params["expected_digest"]
        again = await self.admin.post("/inbox", params=params, content=raw, headers=headers)
        assert again.json() == saved.json()

    async def test_upload_retry_recognizes_only_the_same_waiting_copy(self):
        raw = _picture(1)

        async def send(operation):
            response = await self.admin.post("/inbox", params={"name": "私人备注.png", "operation_id": operation},
                                             content=raw, headers={"Content-Type": "application/octet-stream"})
            assert response.status_code == 200
            return response.json()

        first = await send("a")
        assert first["added"] and first["undo_token"]
        assert await send("a") == first
        duplicate = await send("b")
        assert not duplicate["added"] and "undo_token" not in duplicate
        [path] = self.inbox.glob("*.png")
        other = self.inbox / "other.tmp"
        other.write_bytes(raw)
        other.replace(path)
        replaced = await send("a")
        assert not replaced["added"] and "undo_token" not in replaced

    async def test_adding_a_decided_picture_writes_nothing(self):
        accepted, rejected = _picture(1), _picture(2)
        await self.inspect_and_import(accepted)
        path = self.drop("old.png", rejected, rejected="太模糊")
        for raw, state in ((accepted, "accepted"), (rejected, "rejected")):
            answer = (await self.add("again.png", raw)).json()
            assert (answer["state"], answer["added"]) == (state, False)
        assert [p for p in self.inbox.rglob("*") if p.is_file() and p.name != ".review.lock"] == [path]

    async def test_adding_an_accepted_picture_names_the_one_in_the_library(self):
        raw = _picture(1)
        imported = await self.inspect_and_import(raw)
        answer = (await self.add("again.png", raw)).json()
        assert (answer["meme"], answer["deleted"]) == (imported["id"], False)
        row = {"id": imported["id"], "digest": answer["digest"], "previous": {"tag": [], "series": None}}
        response = await self.admin.post("/batch", json={"action": "trash", "rows": [row]})
        assert response.status_code == 200
        answer = (await self.add("again.png", raw)).json()
        assert (answer["meme"], answer["deleted"]) == (imported["id"], True)

    async def test_added_pictures_with_one_name_keep_both_files(self):
        raws = [_picture(1), _picture(2)]
        answers = await asyncio.gather(*(self.add("a.png", raw) for raw in raws))
        assert [answer.json()["added"] for answer in answers] == [True, True]
        assert {path.read_bytes() for path in self.inbox.glob("a*.png")} == set(raws)

    async def test_adding_never_overwrites_a_file(self):
        raw = _picture(1)
        longer = f"a-{sha256(raw).hexdigest()[:8]}"
        files = {"a.png": _picture(2), f"{longer}.png": _picture(3), f"{longer}-2.png": _picture(4)}
        for name, other in files.items():
            self.drop(name, other)
        assert (await self.add("a.png", raw)).json()["added"]
        actual = {path.name: path.read_bytes() for path in self.inbox.iterdir() if path.name != ".review.lock"}
        assert actual == {**files, f"{longer}-3.png": raw}

    async def test_undo_only_removes_the_requested_upload_in_a_mixed_batch(self):
        raw = _picture(1)
        first = (await self.add("same.png", raw)).json()
        digest = first["digest"]
        legacy = {"digests": [digest]}
        assert (await self.admin.post("/inbox/undo", json=legacy)).json() == {"removed": []}
        assert (await self.admin.post("/inbox/undo", json=_undo_body(first))).json() == {"removed": [digest]}

        latest = (await self.add("same.png", raw)).json()
        assert latest["undo_token"] and first["undo_token"] != latest["undo_token"]
        other = (await self.add("other.png", _picture(2))).json()
        missing = (await self.add("missing.png", _picture(3))).json()
        batch = _undo_body(first, other)
        batch["digests"].extend([other["digest"], missing["digest"]])
        assert (await self.admin.post("/inbox/undo", json=batch)).json() == {"removed": [other["digest"]]}
        assert (await self.admin.post("/inbox/undo", json=batch)).json() == {"removed": []}
        assert (self.inbox / "same.png").read_bytes() == raw
        assert (self.inbox / "missing.png").read_bytes() == _picture(3)
        assert (await self.admin.post("/inbox/undo", json=_undo_body(latest))).json() == {"removed": [digest]}

    async def test_undo_offers_retry_only_for_a_blocked_file(self):
        current = (await self.add("busy.png", _picture(1))).json()
        request = _undo_body(current)
        with patch("admin.inbox.checked_file", side_effect=PermissionError()):
            result = await self.admin.post("/inbox/undo", json=request)
        assert result.json() == {"removed": [], "retry": [current["digest"]]}
        assert (await self.admin.post("/inbox/undo", json=request)).json() == {"removed": [current["digest"]]}

    async def test_undo_deletes_only_unchanged_copies_that_still_wait(self):
        raws = {name: _picture(number) for number, name in enumerate(["copy", "edited", "accepted", "rejected"])}
        digests = {name: sha256(raw).hexdigest() for name, raw in raws.items()}
        uploads = [(await self.add(f"{name}.png", raw)).json() for name, raw in raws.items()]
        own = self.drop("own.png", _picture(10))
        (self.inbox / "edited.png").write_bytes(_picture(11, size=(60, 40)))
        await self.inspect_and_import(raws["accepted"])
        await self.admin.put(f"/inbox/{digests['rejected']}", json={"reason": "太模糊"})

        body = _undo_body(*uploads)
        body["digests"].extend([sha256(own.read_bytes()).hexdigest(), "0" * 64])
        assert (await self.admin.post("/inbox/undo", json=body)).json() == {"removed": [digests["copy"]]}
        left = {p.name for p in self.inbox.rglob("*") if p.is_file() and p.name != ".review.lock"}
        assert left == {"edited.png", "accepted.png", "rejected.png", "own.png"}
        assert (await self.admin.post("/inbox/undo", json=body)).json() == {"removed": []}

    async def test_undo_checks_actual_bytes_and_consumes_the_upload(self):
        raw = _picture(1)
        other = _picture(2)
        size = max(len(raw), len(other))
        raw, other = raw.ljust(size, b"\0"), other.ljust(size, b"\0")
        added = await self.add("original.png", raw)
        assert added.status_code == 200
        body = _undo_body(added.json())
        await self.admin.get("/inbox")
        path = self.inbox / "original.png"
        stat = path.stat()
        path.write_bytes(other)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert (await self.admin.post("/inbox/undo", json=body)).json() == {"removed": []}
        assert path.read_bytes() == other
        listing = (await self.admin.get("/inbox")).json()["pictures"]
        assert listing[0]["digest"] == sha256(other).hexdigest()

        added = await self.add("again.png", _picture(3))
        body = _undo_body(added.json())
        assert (await self.admin.post("/inbox/undo", json=body)).json() == {"removed": body["digests"]}
        new_file = self.drop("again.png", _picture(3))
        assert (await self.admin.post("/inbox/undo", json=body)).json() == {"removed": []}
        assert new_file.read_bytes() == _picture(3)

    async def test_undo_keeps_an_arrival_during_deletion(self):
        raw = _picture(1)
        added = (await self.add("copy.png", raw)).json()
        path = self.inbox / "copy.png"
        unlink = Path.unlink

        def replace_before_delete(staged, *args, **kwargs):
            path.write_bytes(b"new file")
            unlink(staged, *args, **kwargs)

        with patch.object(Path, "unlink", replace_before_delete):
            reply = await self.admin.post("/inbox/undo", json=_undo_body(added))
        assert reply.json()["removed"] == [added["digest"]]
        assert path.read_bytes() == b"new file"

    async def test_undo_keeps_a_new_copy_even_when_the_bytes_match(self):
        raw = _picture(1)
        added = (await self.add("copy.png", raw)).json()
        path = self.inbox / "copy.png"
        path.rename(self.inbox.parent / "moved.png")
        path.write_bytes(raw)
        reply = await self.admin.post("/inbox/undo", json=_undo_body(added))
        assert reply.json() == {"removed": []}
        assert path.read_bytes() == raw

    async def test_reopening_does_not_restore_an_old_undo(self):
        raw = _picture(1)
        added = (await self.add("copy.png", raw)).json()
        digest = added["digest"]
        for reason in ("太模糊", None):
            assert (await self.admin.put(f"/inbox/{digest}", json={"reason": reason})).status_code == 200
        reply = await self.admin.post("/inbox/undo", json=_undo_body(added))
        assert reply.json() == {"removed": []}
        assert (self.inbox / "copy.png").read_bytes() == raw

    async def test_added_name_stays_in_the_queue(self):
        names = {"photo.img": "photo.png", "../../outside.png": "_.._outside.png", ".hidden.png": "hidden.png",
                 "C:\\x:y?.PNG": "C_x_y_.PNG", "": "图片.png", "a" * 200 + ".png": "a" * 100 + ".png",
                 "长" * 200 + ".png": "长" * 76 + ".png"}
        for number, (name, kept) in enumerate(names.items()):
            assert (await self.add(name, _picture(number))).status_code == 200
            assert (self.inbox / kept).read_bytes() == _picture(number)
        assert len((await self.admin.get("/inbox")).json()["pictures"]) == len(names)

    async def test_long_names_leave_room_for_duplicate_suffixes(self):
        raws = [_picture(1), _picture(2)]
        for raw in raws:
            assert (await self.add("图" * 100 + ".png", raw)).json()["added"]
        files = [path for path in self.inbox.iterdir() if path.name != ".review.lock"]
        assert len(files) == 2
        assert {path.read_bytes() for path in files} == set(raws)
        assert all(len(f".{path.name}.part".encode("utf-8")) <= 255 for path in files)

    async def test_only_whole_pictures_can_be_added(self):
        for raw in (b"", b"not a picture", _picture(1)[:-20]):
            response = await self.add("a.png", raw)
            assert response.status_code == 422
            assert response.json()["detail"] == "请选择完整的静态 JPEG 或 PNG"
        assert not self.inbox.exists()

    async def test_unknown_digest_is_404(self):
        response = await self.admin.put("/inbox/" + "0" * 64, json={"reason": "重复了"})
        assert response.status_code == 404

    async def test_damaged_picture_does_not_break_listing(self):
        self.drop("broken.jpg", b"this is not a real jpeg file, just garbage bytes")
        self.drop("good.jpg", _picture(1))
        listing = (await self.admin.get("/inbox")).json()["pictures"]
        broken = self.entry(listing, "broken.jpg")
        assert broken["state"] == "waiting" and broken["similar"] is None
        assert len(listing) == 2

    async def test_missing_folder_is_an_empty_inbox(self):
        assert not self.inbox.exists()
        assert (await self.admin.get("/inbox")).json() == {"folder": str(self.inbox), "pictures": []}
        assert (await self.admin.get("/status")).json()["waiting"] == 0

    async def test_similar_matches_a_resave_but_not_a_different_picture(self):
        library_id = ingest(_gradient(invert=False, quality=95), Metadata(), self.root, self.engine).id
        self.drop("resaved.jpg", _gradient(invert=False, quality=60))
        self.drop("different.jpg", _gradient(invert=True, quality=95))
        listing = (await self.admin.get("/inbox")).json()["pictures"]
        assert self.entry(listing, "resaved.jpg")["similar"] == library_id
        assert self.entry(listing, "different.jpg")["similar"] is None

    def answer(self, *lines: dict | bytes) -> None:
        """What scripts/ask_model.py writes. It also writes fields that the admin doesn't need."""
        self.inbox.mkdir(exist_ok=True)
        with (self.inbox / ".model.jsonl").open("ab") as file:
            for line in lines:
                raw = line if isinstance(line, bytes) else json.dumps({"model": "1", "score": .9, **line}).encode()
                file.write(raw + b"\n")

    async def queue(self) -> dict[str, dict]:
        return {entry["name"]: entry for entry in (await self.admin.get("/inbox")).json()["pictures"]}

    async def test_what_the_models_think(self):
        raws = {name: _picture(number) for number, name in enumerate(("a.png", "b.png", "c.png", "d.png"), 1)}
        digests = {name: sha256(raw).hexdigest() for name, raw in raws.items()}
        for name, raw in raws.items():
            self.drop(name, raw)
        assert all(entry["model"] is None and entry["twin"] is None for entry in (await self.queue()).values())

        self.answer({"digest": digests["a.png"], "answer": "unsure"},
                    {"digest": digests["b.png"], "answer": "yes", "tag": ["大笑", "跑步", "大笑"], "series": "运动健身"},
                    {"digest": digests["c.png"], "answer": "yes"})
        queue = await self.queue()
        assert list(queue) == list(raws)  # The file with the answers isn't a picture.
        assert queue["a.png"]["model"] == {"answer": "unsure", "tag": [], "series": None}
        assert queue["b.png"]["model"] == {"answer": "yes", "tag": ["大笑", "跑步"], "series": "运动健身"}
        assert queue["d.png"]["model"] is None

        self.answer({"digest": digests["a.png"], "answer": "no", "series": "经典日常"})  # A newer version of the models.
        await self.inspect_and_import(raws["b.png"])
        await self.admin.put(f"/inbox/{digests['c.png']}", json={"reason": "太模糊"})
        queue = await self.queue()
        assert queue["a.png"]["model"] == {"answer": "no", "tag": [], "series": "经典日常"}
        assert queue["b.png"]["model"] is None and queue["c.png"]["model"]["answer"] == "yes"

    async def test_answers_that_cannot_be_read_are_left_out(self):
        digests = []
        for number in range(1, 6):
            self.drop(f"{number}.png", _picture(number))
            digests.append(sha256(_picture(number)).hexdigest())
        good = {"digest": digests[4], "answer": "yes"}
        self.answer({"digest": digests[0], "answer": "maybe"},
                    {"digest": digests[1], "answer": "yes", "series": "长" * 41}, {"answer": "yes"},
                    b"\xff\xfe", b"[]", b"", b'{"digest": "' + digests[2].encode() + b'", "ans', good)
        assert [entry["model"] is not None for entry in (await self.queue()).values()] == [False] * 4 + [True]

    async def test_only_one_of_several_copies_stays_unmarked(self):
        raws = {f"{number}.png": _noise(number) for number in range(1, 5)}
        digests = [sha256(raw).hexdigest() for raw in raws.values()]
        for name, raw in raws.items():
            self.drop(name, raw)
        # The queue goes by name, and the models may have seen the pictures in another order.
        self.answer({"digest": digests[2], "answer": "yes"}, {"digest": digests[3], "answer": "yes"},
                    {"digest": digests[1], "answer": "yes", "copy_of": digests[2]},
                    {"digest": digests[0], "answer": "yes", "copy_of": digests[1]})
        async def marks():
            return [(entry["similar"], entry["twin"]) for entry in (await self.queue()).values()]
        assert await marks() == [(None, None), (None, digests[0]), (None, digests[0]), (None, None)]

        await self.admin.put(f"/inbox/{digests[0]}", json={"reason": "太模糊"})
        assert await marks() == [(None, None), (None, None), (None, digests[1]), (None, None)]

        accepted = (await self.inspect_and_import(raws["2.png"]))["id"]
        assert await marks() == [(None, None), (None, None), (accepted, None), (None, None)]

        rows = [{"id": accepted, "digest": digests[1], "previous": {"tag": [], "series": None}}]
        assert (await self.admin.post("/batch", json={"action": "trash", "rows": rows})).status_code == 200
        assert await marks() == [(None, None)] * 4
        taken_down = (await self.queue())["2.png"]
        assert (taken_down["state"], taken_down["meme"]) == ("accepted", accepted)

        uploaded = (await self.inspect_and_import(_noise(5)))["id"]  # It was never in the queue.
        self.answer({"digest": digests[3], "answer": "yes", "copy_of": sha256(_noise(5)).hexdigest()})
        assert await marks() == [(None, None)] * 3 + [(uploaded, None)]

    async def test_a_replaced_original_does_not_come_back_as_a_new_picture(self):
        old, new = _noise(1), _noise(2)
        self.drop("old.png", old)
        self.answer({"digest": sha256(old).hexdigest(), "answer": "yes"})
        item_id = (await self.inspect_and_import(old))["id"]
        response = await self.admin.put(f"/library/{item_id}/image", content=new, headers={
            "x-previous-digest": sha256(old).hexdigest(), "content-type": "application/octet-stream"})
        assert response.status_code == 200
        entry = (await self.queue())["old.png"]
        assert (entry["state"], entry["meme"], entry["model"]) == ("accepted", item_id, None)
        assert (await self.admin.get("/status")).json()["waiting"] == 0
        path = f"/inbox/{sha256(old).hexdigest()}"
        assert (await self.admin.post(path + "/accept", json={})).status_code == 409
        assert (await self.admin.put(path, json={"reason": "太模糊"})).status_code == 409
        assert (await self.admin.put(path, json={"reason": "太模糊", "takedown": True})).status_code == 409
        with Session(self.engine) as db:
            assert db.get_one(Item, item_id).deleted_at is None
        assert (await self.add("same.png", old)).json()["meme"] == item_id


class TestServing(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.root = tmp / "storage"
        self.engine = self.enterContext(store(self.root))
        self.app = create_app(self.root, engine=self.engine, inbox=tmp / "inbox")

    async def test_the_built_page_is_served(self):
        pages = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("admin.server.PAGES", pages))
        app = create_app(self.root, engine=self.engine)
        async with AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN) as client:
            missing = await client.get("/")
            assert missing.status_code == 200 and "npm run build:admin" in missing.text
            (pages / "assets").mkdir()
            (pages / "index.html").write_text("<title>后台</title>", encoding="utf-8")
            (pages / "assets/index.js").write_text("1", encoding="utf-8")
            assert (await client.get("/")).text == "<title>后台</title>"
            assert (await client.get("/assets/index.js")).text == "1"

    async def test_write_under_a_mount_prefix_checks_origin_by_host_not_path(self):
        outer = FastAPI()
        outer.mount("/admin", self.app)
        async with AsyncClient(transport=ASGITransport(app=outer), base_url=ORIGIN) as client:
            same_origin = await client.post("/admin/vocabulary", json={
                "kind": "tag", "action": "create", "name": "测试标签"}, headers=WRITE_HEADERS)
            assert same_origin.status_code == 200

            foreign = await client.post("/admin/vocabulary", json={
                "kind": "tag", "action": "create", "name": "另一个标签"},
                headers={**WRITE_HEADERS, "Origin": "https://example.org"})
            assert foreign.status_code == 403

    async def test_malformed_origin_port_is_rejected_not_a_server_error(self):
        async with AsyncClient(transport=ASGITransport(app=self.app), base_url=ORIGIN) as client:
            response = await client.post("/vocabulary", json={
                "kind": "tag", "action": "create", "name": "随便"},
                headers={**WRITE_HEADERS, "Origin": "http://127.0.0.1:x"})
            assert response.status_code == 403


@pytest.fixture
def small_cache(monkeypatch):
    from collections import OrderedDict
    from admin import inbox

    monkeypatch.setattr(inbox, "_CACHE", OrderedDict())
    monkeypatch.setattr(inbox, "_PICTURES", OrderedDict())
    monkeypatch.setattr(inbox, "_CACHE_LIMIT", 4)
    monkeypatch.setattr(inbox, "_BATCH_SIZE", 2)
    return inbox


def test_large_inbox_scan_limits_pending_reads_and_retained_fingerprints(tmp_path, small_cache):
    inbox = small_cache
    paths = []

    def originals():
        for i in range(9):
            path = tmp_path / f"{i}.png"
            path.write_bytes(_picture(i))
            paths.append(path)
            yield path

    results = inbox.file_digests(originals())
    first = next(results)
    assert len(paths) == 2
    assert [first, *results] == [(p, sha256(p.read_bytes()).hexdigest()) for p in paths]
    assert len(inbox._CACHE) == len(inbox._PICTURES) == 4


def test_repeated_scans_only_reread_overflow_and_changed_files(tmp_path, small_cache):
    inbox = small_cache
    paths = [tmp_path / f"{i}.png" for i in range(5)]
    for i, path in enumerate(paths):
        path.write_bytes(_picture(i))

    def scan(files, expected_reads):
        with patch.object(inbox, "_fingerprint", wraps=inbox._fingerprint) as read:
            assert list(inbox.file_digests(iter(files))) == [(p, sha256(p.read_bytes()).hexdigest()) for p in files]
            assert read.call_count == expected_reads
        assert len(inbox._CACHE) == len(inbox._PICTURES) == 4

    scan(paths[:4], 4)
    scan(paths[:4], 0)
    paths[0].write_bytes(_picture(6, size=(90, 80)))
    scan(paths[:4], 1)
    scan(paths[:4], 0)
    for _ in range(3):
        scan(paths, 1)
    paths[-1].write_bytes(_picture(7, size=(100, 90)))
    scan(paths, 2)
    scan(paths, 1)


def test_pending_read_shared_even_when_other_scans_fill_cache(tmp_path, small_cache):
    inbox = small_cache
    paths = [tmp_path / f"{i}.png" for i in range(8)]
    for i, path in enumerate(paths):
        path.write_bytes(_picture(i))
    release = Event()
    read = inbox._fingerprint

    def pause(path):
        if path == paths[1]:
            assert release.wait(10)
        return read(path)

    with patch.object(inbox, "_fingerprint", side_effect=pause) as reads:
        first = inbox.file_digests(paths[:2])
        second = inbox.file_digests(paths[:2])
        try:
            assert next(first)[0] == paths[0]
            assert len(list(inbox.file_digests(paths[2:]))) == 6
            assert next(second)[0] == paths[0]
        finally:
            release.set()
        assert list(first) == list(second) == [(paths[1], sha256(paths[1].read_bytes()).hexdigest())]
        assert sum(call.args[0] == paths[1] for call in reads.call_args_list) == 1


def test_forget_prevents_deferred_result_from_restoring_stale_digest(tmp_path, small_cache):
    inbox = small_cache
    paths = [tmp_path / f"{i}.png" for i in range(5)]
    for i, path in enumerate(paths):
        path.write_bytes(_picture(i).ljust(512, b"\0"))
    scan = inbox.file_digests(paths)
    for path in paths:
        assert next(scan)[0] == path
    target = paths[-1]
    previous = target.stat()
    replacement = _picture(9).ljust(512, b"\0")
    target.write_bytes(replacement)
    os.utime(target, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    inbox._forget(target)
    assert not list(scan)
    assert list(inbox.file_digests([target])) == [(target, sha256(replacement).hexdigest())]


def test_file_digests_single_pass_and_read_failures(tmp_path):
    from admin import inbox

    path = tmp_path / "one.png"
    raw = _picture(1)
    with pytest.raises(FileNotFoundError):
        list(inbox.file_digests(iter([path])))
    path.write_bytes(raw)
    with patch.object(inbox, "_fingerprint", side_effect=PermissionError), pytest.raises(PermissionError):
        list(inbox.file_digests(iter([path])))
    assert list(inbox.file_digests(iter([path]))) == [(path, sha256(raw).hexdigest())]


def test_file_digests_retries_other_failures_after_aborting_batch(tmp_path):
    from admin import inbox
    paths = [tmp_path / "a.png", tmp_path / "b.png"]
    for i, path in enumerate(paths):
        path.write_bytes(_picture(i))

    def unavailable(path):
        raise PermissionError(path)

    # Both tasks complete, but the first exception interrupts iteration before the second result.
    with ThreadPoolExecutor(max_workers=2) as pool, patch.object(inbox, "_DECODERS", pool), \
            patch.object(inbox, "_fingerprint", unavailable), pytest.raises(PermissionError) as error:
        list(inbox.file_digests(paths))
    assert error.value.args == (paths[0],)
    assert list(inbox.file_digests(paths)) == [(p, sha256(p.read_bytes()).hexdigest()) for p in paths]


def test_waiting_count_skips_rejected_files(tmp_path):
    from admin import inbox

    folder = tmp_path / inbox.REJECTED / inbox.REASONS[0]
    folder.mkdir(parents=True)
    (folder / "rejected.png").write_bytes(_picture(1))
    with patch.object(inbox, "_fingerprint") as read:
        assert inbox.count_waiting(tmp_path, Mock(), tmp_path) == 0
        read.assert_not_called()


def test_similarity_keeps_distance_threshold_and_lowest_id_tie_break():
    from admin.inbox import _similar

    assert _similar(0, [(1, 127)]) is None
    assert _similar(0, [(7, 63), (3, 126), (1, 127)]) == 3
    assert _similar(0, [(1, 63), (8, 3), (6, 1), (5, 2)]) == 5
