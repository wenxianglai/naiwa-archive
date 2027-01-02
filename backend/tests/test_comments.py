import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from httpx import ASGITransport, AsyncClient
from sqlalchemy.orm import Session

from admin.server import create_app as admin
from app.main import create_app
from app.models import ArchiveItem, Comment, Notification
from app.services.ingest import Metadata, ingest
from scripts.export_contract import DOCS
from tests.auth_helpers import PASSWORD, signup
from tests.stores import store


class TestComments(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = self.enterContext(store(root))
        for name in ("1.jpg", "2.png"):
            ingest((DOCS / "mock/images" / name).read_bytes(), Metadata(), root, self.engine)
        site = create_app(root, engine=self.engine)
        site.state.allow_custom_avatar = True
        await self.enterAsyncContext(site.router.lifespan_context(site))
        self.a, self.b, self.guest = [await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=site), base_url="https://localhost/api/v1/")) for _ in range(3)]
        self.admin = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=admin(root, engine=self.engine, inbox=root / "inbox")),
            base_url="http://localhost", headers={"X-Naiwa-Admin": "1"}))
        await signup(self.a, username="小蛙")
        await signup(self.b, username="路人")
        self.url = "memes/1/comments"

    async def post(self, client, text, target=None):
        result = await client.post(self.url, json={"text": text, "reply_to_id": target})
        assert result.status_code == 200, result.text
        return result.json()["id"]

    async def decide(self, id, action="approve", previous="pending", replies=0):
        return await self.admin.post(f"/comments/{id}/review", json={
            "action": action, "previous": previous, "replies": replies,
            **({"reason": "请修改后重发"} if action == "reject" else {}),
        })

    async def rows(self, client):
        return (await client.get(self.url)).json()["data"]

    async def inbox(self, client, suffix=""):
        result = await client.get("me/notifications" + suffix)
        assert result.status_code == 200 and "no-store" in result.headers["cache-control"]
        return result.json()

    async def test_inbox_category_unread_pages_and_scoped_read(self):
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).contributor_id = 1
        top = await self.post(self.a, "自己的评论")
        assert (await self.decide(top)).is_success
        assert (await self.b.put("memes/1/like")).is_success
        assert (await self.decide(await self.post(self.b, "评论投稿"))).is_success
        assert (await self.b.put(f"comments/{top}/vote", json={"choice": "up"})).is_success
        assert (await self.decide(await self.post(self.b, "直接回复", top))).is_success
        assert (await self.decide(await self.post(self.a, "退回的回复", top), "reject")).is_success

        expected = {"comments": ["reply", "submission"], "likes": ["comment_like", "submission_like"],
                    "reviews": ["reply_review", "comment_review"]}
        boxes = {}
        for key, kinds in expected.items():
            box = await self.inbox(self.a, f"?category={key}&include_likes=true&include_reviews=true")
            assert [row["kind"] for row in box["data"]] == kinds and box["unread"] == 2
            boxes[key] = box["data"]
        read = "me/notifications/read"
        assert (await self.a.get("me/notifications?category=invalid")).status_code == 422
        assert (await self.a.post(read, json={"category": "invalid", "through": 1})).status_code == 422
        # 不接受其他分类的编号，也不越过打开列表后收到的新消息。
        assert (await self.a.post(read, json={"category": "likes", "through": boxes["reviews"][0]["id"]})).is_success
        assert (await self.inbox(self.a, "?category=all&limit=0"))["unread"] == 6
        assert (await self.a.post(read, json={"id": boxes["comments"][0]["id"]})).is_success
        assert (await self.a.post(read, json={"category": "likes", "through": boxes["likes"][0]["id"]})).is_success
        assert (await self.inbox(self.a, "?category=likes&unread_only=true"))["data"] == []
        assert len((await self.inbox(self.a, "?category=likes"))["data"]) == 2
        assert (await self.inbox(self.a, "?category=comments&unread_only=true"))["data"] == boxes["comments"][1:]
        query = "?category=all&unread_only=true&limit=2"
        page = await self.inbox(self.a, query)
        assert page["data"] == [boxes["reviews"][0], boxes["comments"][1]]
        older = await self.inbox(self.a, query + f"&before={page['next_before']}")
        assert older["data"] == boxes["reviews"][1:] and older["next_before"] is None
        assert page["unread"] == older["unread"] == 3
        assert (await self.decide(await self.post(self.a, "新的审核"))).is_success
        assert (await self.a.post(read, json={"category": "reviews", "through": page["data"][0]["id"]})).is_success
        assert (await self.inbox(self.a, "?category=reviews"))["unread"] == 1
        assert (await self.inbox(self.a, "?category=all"))["unread"] == 2

    async def test_private_review_results_and_rejected_focus(self):
        reviews = "?include_reviews=true"
        top = await self.post(self.a, "审核中的评论")
        assert not (await self.inbox(self.a, reviews))["data"]
        assert (await self.decide(top)).is_success
        assert (await self.decide(top)).status_code == 409
        mine, = (await self.inbox(self.a, reviews))["data"]
        assert mine["kind"] == "comment_review" and mine["outcome"] == "approved"
        assert mine["comment_id"] == top and mine["reason"] is None
        assert not (await self.inbox(self.a))["data"]
        reply = await self.post(self.b, "没有通过的回复", top)
        path = f"/comments/{reply}/review"
        reject = {"action": "reject", "previous": "pending", "replies": 0}
        for reason in (None, "", "  ", "字"*121, "\0"):
            assert (await self.admin.post(path, json={**reject, "reason": reason})).status_code == 422
        assert not (await self.inbox(self.b, reviews))["data"]
        assert (await self.admin.post(path, json={**reject, "reason": "  请勿重复发言  "})).is_success
        result, = (await self.inbox(self.b, reviews))["data"]
        assert result["kind"] == "reply_review" and result["outcome"] == "rejected"
        assert result["reason"] == "请勿重复发言" and result["comment_id"] == reply
        assert (await self.admin.get("/comments?status=rejected")).json()["items"][0]["reason"] == result["reason"]
        assert (await self.inbox(self.a, reviews))["data"] == [mine]
        newer = await self.post(self.a, "更新的发言")
        assert (await self.decide(newer)).is_success
        link = f"{self.url}?focus={reply}"
        data = (await self.b.get(link)).json()["data"]
        assert data[0]["id"] == top and data[1]["reason"] == result["reason"]
        for client in (self.a, self.guest):
            response = await client.get(link)
            assert response.json()["data"][0]["id"] == newer and result["reason"] not in response.text
        assert (await self.b.post("me/notifications/read", json={"through": result["id"], "include_reviews": True})).is_success
        assert (await self.inbox(self.b, reviews))["unread"] == 0
        approved = await self.post(self.b, "通过的回复", top)
        assert (await self.decide(approved)).is_success
        assert (await self.inbox(self.a, reviews))["data"][0]["kind"] == "reply"
        assert (await self.inbox(self.b, reviews))["data"][0]["kind"] == "reply_review"
        assert (await self.decide(top, "delete", "approved", 2)).is_success
        assert not (await self.inbox(self.b, reviews))["data"]

    async def test_picture_like_notification_consent_and_undo(self):
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).contributor_id = 1
        url = "memes/1/like"
        all_types = "?include_likes=true"
        assert (await self.a.put(url)).is_success
        assert (await self.b.put("memes/2/like")).is_success
        assert not (await self.inbox(self.a, all_types))["data"]
        assert (await self.b.patch("me", json={"profile_public": True})).is_success
        results = await asyncio.gather(self.b.put(url), self.b.put(url))
        assert all(r.is_success for r in results)
        assert (await self.inbox(self.a))["unread"] == 0
        box = await self.inbox(self.a, all_types)
        row, = box["data"]
        assert row["kind"] == "submission_like" and row["meme_id"] == 1
        assert row["author"] is None and row["text"] is None and row["comment_id"] is None
        assert "路人" not in str(box) and "liker_id" not in row
        assert (await self.inbox(self.a, all_types + "&limit=0"))["unread"] == 1
        assert not (await self.inbox(self.b, all_types))["data"]
        assert (await self.b.patch("me", json={"likes_public": True})).is_success
        named = (await self.inbox(self.a, all_types))["data"][0]
        assert named["author"]["nickname"] == "路人" and named["id"] == row["id"]
        assert (await self.b.patch("me", json={"profile_public": False})).is_success
        assert (await self.inbox(self.a, all_types))["data"][0]["author"] is None
        assert (await self.a.post("me/notifications/read", json={"id": row["id"]})).is_success
        assert (await self.b.put(url)).is_success
        assert (await self.inbox(self.a, all_types))["unread"] == 0
        assert (await self.b.delete(url)).is_success
        assert not (await self.inbox(self.a, all_types))["data"]
        assert (await self.b.put(url)).is_success
        assert (await self.inbox(self.a, all_types))["unread"] == 1
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).contributor_id = 2
        for client in [self.a, self.b]:
            assert not (await self.inbox(client, all_types))["data"]

    async def test_comment_and_reply_like_notifications(self):
        top = await self.post(self.a, "主评论")
        assert (await self.decide(top)).is_success
        reply = await self.post(self.a, "自己的回复", top)
        assert (await self.decide(reply)).is_success
        all_types = "?include_likes=true"
        url = f"comments/{top}/vote"
        assert (await self.a.put(url, json={"choice": "up"})).is_success
        assert (await self.b.put(url, json={"choice": "down"})).is_success
        assert not (await self.inbox(self.a, all_types))["data"]
        for target in [top, reply, reply]:
            assert (await self.b.put(f"comments/{target}/vote", json={"choice": "up"})).is_success
        response = await self.post(self.b, "回复作者", top)
        assert (await self.decide(response)).is_success
        box = await self.inbox(self.a, all_types)
        assert box["unread"] == 3
        direct, nested, root = box["data"]
        assert direct["kind"] == "reply" and direct["author"]["nickname"] == "路人"
        assert nested["kind"] == "reply_like" and nested["comment_id"] == reply and nested["text"] == "自己的回复"
        assert root["kind"] == "comment_like" and root["comment_id"] == top and root["text"] == "主评论"
        assert nested["author"] is None and root["author"] is None
        assert (await self.b.patch("me", json={"profile_public": True, "likes_public": True})).is_success
        page = await self.inbox(self.a, all_types + "&limit=2")
        assert page["next_before"] == nested["id"] and page["data"][1]["author"]["id"] == 2
        read = "me/notifications/read"
        assert (await self.a.post(read, json={"through": direct["id"]})).is_success
        assert (await self.inbox(self.a, all_types))["unread"] == 2
        assert (await self.a.post(read, json={"through": direct["id"], "include_likes": True})).is_success
        assert (await self.inbox(self.a, all_types))["unread"] == 0
        assert (await self.b.put(url, json={"choice": "down"})).is_success
        assert (await self.b.put(f"comments/{reply}/vote", json={"choice": None})).is_success
        assert (await self.inbox(self.a, all_types))["data"] == [dict(direct, read=True)]
        assert (await self.b.put(url, json={"choice": "up"})).is_success
        assert (await self.inbox(self.a, all_types))["unread"] == 1
        assert (await self.decide(top, "delete", "approved", 2)).is_success
        assert not (await self.inbox(self.a, all_types))["data"]

    async def test_notifications_only_after_approval_and_for_direct_recipient(self):
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).contributor_id = 1
        assert (await self.guest.get("me/notifications")).status_code == 401
        assert (await self.guest.post("me/notifications/read", json={"id": 1})).status_code == 401
        own = await self.post(self.a, "自己的投稿")
        assert (await self.decide(own)).is_success
        rejected = await self.post(self.b, "待退回")
        assert (await self.decide(rejected, "reject")).is_success
        top = await self.post(self.b, "收到了吗")
        assert not (await self.inbox(self.a))["data"]
        results = await asyncio.gather(self.decide(top), self.decide(top))
        assert sorted(result.status_code for result in results) == [200, 409]
        first = await self.inbox(self.a)
        message, = first["data"]
        assert first["unread"] == 1 and not message["read"] and message["kind"] == "submission"
        assert message["comment_id"] == top and message["author"]["nickname"] == "路人"
        assert not (await self.inbox(self.b))["data"]
        reply = await self.post(self.a, "收到", top)
        assert not (await self.inbox(self.b))["data"]
        assert (await self.decide(reply)).is_success
        notice, = (await self.inbox(self.b))["data"]
        assert notice["comment_id"] == reply and notice["kind"] == "reply"
        nested = await self.post(self.b, "再回复", reply)
        assert (await self.decide(nested)).is_success
        self_reply = await self.post(self.b, "自己回复", nested)
        assert (await self.decide(self_reply)).is_success
        assert [n["comment_id"] for n in (await self.inbox(self.a))["data"]] == [nested, top]
        assert (await self.inbox(self.b))["unread"] == 1
        assert (await self.decide(reply, "delete", "approved")).is_success
        assert (await self.inbox(self.b))["unread"] == 0
        assert (await self.inbox(self.a))["unread"] == 1
        assert (await self.decide(top, "delete", "approved", 2)).is_success
        assert not (await self.inbox(self.a))["data"]

    async def test_private_read_state_paging_and_visibility(self):
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).contributor_id = 1
        for text in ["甲", "乙", "丙"]:
            assert (await self.decide(await self.post(self.b, text))).is_success
        assert (await self.inbox(self.a, "?limit=0")) == {"user_id": 1, "data": [], "unread": 3, "next_before": None}
        newest = await self.inbox(self.a, "?limit=1")
        latest = newest["next_before"]
        assert newest["data"][0]["text"] == "丙"
        older = (await self.inbox(self.a, f"?before={latest}"))["data"]
        assert [row["text"] for row in older] == ["乙", "甲"]
        read = "me/notifications/read"
        for change in [{"id": latest}, {"through": latest}]:
            assert (await self.b.post(read, json=change)).is_success
        assert (await self.inbox(self.a))["unread"] == 3
        for invalid in [{}, {"id": True}, {"id": 0}, {"id": 1, "through": latest}]:
            assert (await self.a.post(read, json=invalid)).status_code == 422
        assert (await self.a.post(read, json={"id": latest}, headers={"Origin": "https://bad.example"})).status_code == 403
        for _ in range(2):
            assert (await self.a.post(read, json={"id": older[0]["id"]})).is_success
        assert (await self.inbox(self.a))["unread"] == 2
        assert (await self.decide(await self.post(self.b, "新收到"))).is_success
        assert (await self.a.post(read, json={"through": latest})).is_success
        box = await self.inbox(self.a)
        assert box["unread"] == 1 and [n["read"] for n in box["data"]] == [False, True, True, True]
        with Session(self.engine) as db, db.begin():
            db.get_one(ArchiveItem, 1).contributor_id = None
        assert not (await self.inbox(self.a))["data"]
        with Session(self.engine) as db, db.begin():
            item = db.get_one(ArchiveItem, 1)
            item.contributor_id = 1
            item.deleted_at = item.created_at
        assert (await self.inbox(self.a))["unread"] == 0
        assert (await self.a.request("DELETE", "me", json={"current_password": PASSWORD})).is_success
        with Session(self.engine) as db:
            assert db.query(Notification).filter_by(user_id=1).count() == 0
            assert db.query(Notification).filter_by(user_id=2).count() == 4

    async def test_activity_consent_and_cursor(self):
        feed = "users/1?include_comments=true"
        top = await self.post(self.a, "主评论")
        assert (await self.decide(top)).is_success
        other = await self.post(self.b, "来啦", top)
        assert (await self.decide(other)).is_success
        nested = await self.post(self.a, "再次回复", other)
        assert (await self.decide(nested)).is_success
        rejected = await self.post(self.a, "未通过", top)
        assert (await self.decide(rejected, "reject")).is_success
        await self.post(self.a, "待审")
        assert (await self.guest.get(feed)).status_code == 404
        await self.a.patch("me", json={"profile_public": True})
        await self.a.put("memes/1/like")
        with Session(self.engine) as db, db.begin():
            db.get_one(Comment, nested).created_at = db.get_one(Comment, top).created_at
        for client in (self.guest, self.a):
            data = (await client.get(feed)).json()["data"]
            assert [row["comment_id"] for row in data] == [nested, top]
            assert data[0]["is_reply"] and data[0]["reply_to"] == "路人"
            assert not data[1]["is_reply"] and data[1]["text"] == "主评论"
        assert not (await self.guest.get("users/1")).json()["data"]
        assert not (await self.guest.get(feed + "&tab=post")).json()["data"]
        page = (await self.guest.get(feed + "&limit=1")).json()
        cursor = page["next_cursor"]
        assert cursor and page["data"][0]["comment_id"] == nested
        after = (await self.guest.get(feed + "&cursor=" + cursor)).json()
        assert [row["comment_id"] for row in after["data"]] == [top] and not after["next_cursor"]
        assert (await self.guest.get("users/1?cursor=" + cursor)).status_code == 422
        await self.a.patch("me", json={"likes_public": True})
        assert sorted(row["kind"] for row in (await self.guest.get(feed)).json()["data"]) == ["comment", "comment", "like"]
        assert (await self.decide(other, "delete", "approved")).is_success
        data = (await self.guest.get(feed)).json()["data"]
        reply = next(row for row in data if row.get("comment_id") == nested)
        assert reply["is_reply"] and reply["reply_to"] is None
        with Session(self.engine) as db, db.begin():
            item = db.get_one(ArchiveItem, 1)
            item.deleted_at = item.created_at
        assert not (await self.guest.get(feed)).json()["data"]

    async def test_focus_includes_whole_thread_without_skipping_next_page(self):
        top = await self.post(self.a, "较早的主评论")
        assert (await self.decide(top)).is_success
        reply = await self.post(self.b, "目标回复", top)
        assert (await self.decide(reply)).is_success
        pending = await self.post(self.b, "未公开", top)
        with Session(self.engine) as db, db.begin():
            db.add_all(Comment(user_id=1, meme_id=1, text=str(i), status="approved") for i in range(22))
        plain = await self.rows(self.guest)
        assert len(plain) == 20 and not any(row["id"] == top for row in plain)
        assert (await self.guest.get(f"{self.url}?focus={pending}")).json()["data"] == plain
        url = f"{self.url}?focus={reply}"
        first = (await self.guest.get(url)).json()
        assert [row["id"] for row in first["data"][:2]] == [top, reply]
        second = (await self.guest.get(url + "&offset=20")).json()
        assert first["total"] == len({row["id"] for row in first["data"] + second["data"]}) == 24
        assert not (await self.guest.get(f"memes/2/comments?focus={reply}")).json()["data"]
        assert (await self.decide(top, "delete", "approved", 2)).is_success
        assert (await self.guest.get(url)).json()["data"] == plain

    async def test_privacy_reply_vote_and_delete(self):
        raw = (DOCS / "mock/images/2.png").read_bytes()
        assert (await self.a.put("me/avatar", content=raw, headers={"Content-Type": "application/octet-stream"})).is_success
        top = await self.post(self.a, "  你好\n小蛙  ")
        assert (await self.rows(self.a))[0]["status"] == "pending"
        assert not await self.rows(self.b) and not await self.rows(self.guest)
        assert (await self.guest.get(f"comments/{top}/avatar")).status_code == 404
        assert (await self.b.post(self.url, json={"text": "hi", "reply_to_id": top})).status_code == 404
        assert (await self.b.put(f"comments/{top}/vote", json={"choice": "up"})).status_code == 404
        assert (await self.admin.get("/status")).json()["comments"] == 1
        assert (await self.decide(top)).is_success
        item, = await self.rows(self.guest)
        assert item["text"] == "你好\n小蛙" and item["author"]["nickname"] == "小蛙"
        assert set(item["author"]) == {"nickname", "id", "avatar_id", "has_custom_avatar"}
        assert (await self.guest.get("users/1")).status_code == 404
        assert (await self.guest.get(f"comments/{top}/avatar")).headers["content-type"] == "image/png"
        await self.a.patch("me", json={"profile_public": True})
        assert (await self.guest.get("users/1")).is_success
        assert (await self.b.post("memes/2/comments", json={"text": "hi", "reply_to_id": top})).status_code == 404
        reply = await self.post(self.b, "回复", top)
        assert len(await self.rows(self.b)) == 2 and len(await self.rows(self.a)) == 1
        assert (await self.admin.get("/comments")).json()["items"][0]["context"] == item["text"]
        assert (await self.decide(reply)).is_success
        nested = await self.post(self.a, "第二层", reply)
        assert (await self.decide(nested)).is_success
        last = (await self.rows(self.guest))[-1]
        assert last["root_id"] == top and last["reply_to"] == "路人"
        for choice, count in [("up", 1), ("up", 1), ("down", 0), (None, 0)]:
            result = await self.b.put(f"comments/{top}/vote", json={"choice": choice})
            assert result.json() == {"choice": choice, "likes": count}
            assert (await self.rows(self.b))[0]["vote"] == choice
            assert (await self.rows(self.guest))[0]["vote"] is None
        assert (await self.b.delete(f"comments/{top}")).status_code == 404
        assert (await self.decide(top, "delete", "approved", 1)).status_code == 409
        assert (await self.decide(reply, "delete", "approved")).is_success
        assert (await self.rows(self.guest))[-1]["reply_to"] is None
        assert (await self.decide(top, "delete", "approved", 1)).json()["count"] == 2
        assert not await self.rows(self.guest)
        assert (await self.guest.get(f"comments/{top}/avatar")).status_code == 404

    async def test_invalid_and_rejected(self):
        assert (await self.guest.post(self.url, json={"text": "hi"})).status_code == 401
        assert (await self.a.post(self.url, json={"text": "hi"}, headers={"Origin": "https://bad.example"})).status_code == 403
        for body in [{"text": "  "}, {"text": "a" * 301}, {"text": "a\x00"}, {"text": "hi", "user_id": 2},
                     {"text": "hi", "status": "approved"}, {"text": "hi", "reply_to_id": True}]:
            assert (await self.a.post(self.url, json=body)).status_code == 422
        key = await self.post(self.a, "退回")
        assert (await self.decide(key, "reject")).is_success
        assert (await self.rows(self.a))[0]["status"] == "rejected"
        review, = (await self.inbox(self.a, "?include_reviews=true"))["data"]
        assert review["kind"] == "comment_review" and review["reason"] == "请修改后重发"
        assert not await self.rows(self.b)
        assert (await self.decide(key)).status_code == 409
        assert (await self.a.delete(f"comments/{key}")).is_success
        assert not await self.rows(self.a)

    async def test_concurrent_moderation_and_account_removal(self):
        key = await self.post(self.a, "新评论")
        results = await asyncio.gather(self.decide(key), self.decide(key))
        assert sorted(result.status_code for result in results) == [200, 409]
        await self.post(self.b, "待审回复", key)
        assert (await self.a.request("DELETE", "me", json={"current_password": PASSWORD})).is_success
        assert not await self.rows(self.b)
        assert (await self.admin.get("/comments")).json()["count"] == 0

    async def test_hidden_picture(self):
        key = await self.post(self.a, "待审核")
        with Session(self.engine) as db, db.begin():
            item = db.get_one(ArchiveItem, 1)
            item.deleted_at = item.created_at
        assert (await self.decide(key)).status_code == 409
        assert (await self.a.get(self.url)).status_code == 404
        assert (await self.b.post(self.url, json={"text": "不可见"})).status_code == 404
