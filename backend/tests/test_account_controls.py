"""使用独立图库验证管理端设置与网站实际权限。"""
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import ArchiveItem, Comment, Submission, User, UserSession
from tests.stores import store
from tests.auth_helpers import PASSWORD, signup
from tests.test_dashboard import _AdminCase, _picture


class TestAccountControls(_AdminCase):
    async def asyncSetUp(self):
        with patch.dict(os.environ, NAIWA_ALLOW_CUSTOM_AVATAR="1"):
            await super().asyncSetUp()
        self.picture = self.ingest_picture(1)
        self.uid = (await signup(self.api, username="小蛙"))["data"]["id"]
        self.path = f"/users/{self.uid}"
        self.like = f"memes/{self.picture}/like"
        self.comments = f"memes/{self.picture}/comments"
        self.previous = []

    async def restrict(self, feature, disabled=True):
        result = await self.admin.post(self.path + "/restrictions", json={
            "feature": feature, "disabled": disabled, "previous": self.previous})
        assert result.status_code == 200, result.text
        self.previous = result.json()
        assert (feature in self.previous) == disabled

    async def events(self, kind="all"):
        return (await self.admin.get(self.path + "/activity", params={"kind": kind})).json()

    async def test_ban_revokes_sessions_and_preserves_limits(self):
        await self.restrict("comment")
        token = dict(self.api.cookies)
        login = {"user_id": self.uid, "password": PASSWORD}
        self.api.cookies.clear()
        assert (await self.api.post("auth/login", json=login)).status_code == 200
        await self.restrict("ban")
        assert (await self.api.get("me")).status_code == 401
        assert (await self.api.post("auth/login", json=login)).status_code == 403
        with Session(self.engine) as db:
            assert db.query(UserSession).filter_by(user_id=self.uid).count() == 0
        assert (await self.admin.get("/users")).json()[0]["restrictions"] == ["ban", "comment"]
        change = {"feature": "comment", "disabled": False, "previous": self.previous}
        assert (await self.admin.post(self.path + "/restrictions", json=change)).status_code == 409
        await self.restrict("ban", False)
        assert (await self.admin.post(self.path + "/restrictions", json=change)).status_code == 409
        self.api.cookies.update(token)
        assert (await self.api.get("me")).status_code == 401
        self.api.cookies.clear()
        assert (await self.api.post("auth/login", json=login)).status_code == 200
        assert (await self.api.post(self.comments, json={"text": "测试"})).status_code == 403
        await self.restrict("comment", False)
        assert (await self.api.post(self.comments, json={"text": "测试"})).status_code == 200

    async def test_name_avatar_and_submission(self):
        await self.restrict("name")
        await self.restrict("avatar")
        await self.restrict("submit")
        assert (await self.api.patch("me", json={"username": "大蛙"})).status_code == 403
        assert (await self.api.patch("me", json={"bio": "个人简介"})).status_code == 200
        assert (await self.api.patch("me", json={"avatar_id": 1})).status_code == 403
        content = _picture(2)
        headers = {"Content-Type": "application/octet-stream"}
        assert (await self.api.put("me/avatar", content=content, headers=headers)).status_code == 403
        assert (await self.api.post("me/submissions", content=content, headers=headers)).status_code == 403
        assert (await self.admin.get(self.path + "/avatar")).status_code == 404
        await self.restrict("avatar", False)
        assert (await self.api.put("me/avatar", content=content, headers=headers)).status_code == 200
        assert (await self.admin.get("/users")).json()[0]["has_custom_avatar"]
        avatar = await self.admin.get(self.path + "/avatar")
        assert avatar.status_code == 200 and avatar.content == (await self.api.get("me/avatar")).content
        await self.restrict("submit", False)
        assert (await self.api.post("me/submissions", content=content, headers=headers)).status_code == 200
        rows = await self.events("submit")
        assert len(rows) == 1
        assert (await self.admin.post(self.path + "/activity/remove", json={"rows": rows})).status_code == 200
        assert not await self.events()
        with Session(self.engine) as db:
            assert db.get_one(Submission, rows[0]["id"]).payload

    async def test_like_and_save(self):
        with Session(self.engine) as db, db.begin():
            row = Comment(user_id=self.uid, text="测试", status="approved", meme_id=self.picture)
            db.add(row)
            db.flush()
            vote = f"comments/{row.id}/vote"
        await self.restrict("save")
        assert (await self.api.put(self.like)).status_code == 403
        assert (await self.api.put(vote, json={"choice": "up"})).status_code == 200
        await self.restrict("save", False)
        assert (await self.api.put(self.like)).status_code == 200
        await self.restrict("like")
        assert (await self.api.delete(self.like)).status_code == 200
        assert (await self.api.put(self.like)).status_code == 403
        assert (await self.api.put(vote, json={"choice": None})).status_code == 200
        assert (await self.api.put(vote, json={"choice": "up"})).status_code == 403

    async def test_scoped_atomic_removal(self):
        assert (await self.api.put(self.like)).status_code == 200
        assert (await self.api.post(self.comments, json={"text": "原评论"})).status_code == 200
        like, = await self.events("like")
        comment, = await self.events("comment")
        other = (await signup(self.api, username="另一只蛙"))["data"]["id"]
        assert (await self.api.post(self.comments, json={"text": "其他人"})).status_code == 200
        foreign, = (await self.admin.get(f"/users/{other}/activity")).json()
        path = self.path + "/activity/remove"
        for invalid in [foreign, dict(comment, at="旧快照"), dict(comment, status="approved")]:
            assert (await self.admin.post(path, json={"rows": [like, invalid]})).status_code == 409
            assert await self.events("like") == [like]
        assert (await self.admin.post(path, json={"rows": [like, comment]})).json() == {"count": 2}
        assert not await self.events()
        with Session(self.engine) as db:
            assert db.get_one(ArchiveItem, self.picture).likes == 0
            assert db.get_one(Comment, foreign["id"]).user_id == other

    async def test_replies_protected_and_feed_bounded(self):
        with Session(self.engine) as db, db.begin():
            for i in range(8):
                db.add(Comment(user_id=self.uid, text=str(i), status="approved", meme_id=self.picture))
            db.flush()
        rows = await self.events()
        assert len(rows) == 6
        with Session(self.engine) as db, db.begin():
            db.add(Comment(user_id=self.uid, text="回复", status="pending", meme_id=self.picture,
                           root_id=rows[-1]["id"]))
        result = await self.admin.post(self.path + "/activity/remove", json={"rows": rows})
        assert result.status_code == 409
        with Session(self.engine) as db:
            assert db.query(Comment).count() == 9


def test_existing_account_keeps_access(tmp_path):
    with store(tmp_path, revision="pg_0019") as engine, engine.connect() as db:
        with db.begin():
            db.execute(text("INSERT INTO users (username, password_hash) VALUES ('小蛙', '!')"))
        if db.dialect.name == "postgresql":
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["connection"] = db
            command.upgrade(config, "head")
        with Session(db) as session:
            user = session.query(User).filter_by(username="小蛙").one()
            assert user.restrictions == []
        if db.dialect.name == "postgresql":
            with db.begin():
                db.execute(text("""UPDATE users SET restrictions='["ban"]'"""))
            with pytest.raises(RuntimeError, match="仍有账号限制"):
                command.downgrade(config, "pg_0019")
