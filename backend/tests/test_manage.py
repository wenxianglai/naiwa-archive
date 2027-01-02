from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import AsyncClient, ASGITransport
from PIL import Image
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from admin.server import create_app
from app.main import create_app as public
from app.models import ArchiveItem, Series, SimilarMeme, User
from app.services.explore_features import PrecomputeError
from app.services.ingest import Metadata, ingest
from scripts.export_contract import DOCS
from tests.stores import record_scan, store
from tests.auth_helpers import signup


def raw(name):
    return (DOCS / "mock/images" / name).read_bytes()


def snapshot(row):
    return dict(id=row["id"], digest=row["digest"],
                previous=dict(tag=row["tag"], series=row["series"]))


class TestManage(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp)
        self.engine = self.enterContext(store(self.root))
        for name, labels in [("1.jpg", ["笑", "经典"]), ("2.png", ["笑"]), ("3.jpg", [])]:
            ingest(raw(name), Metadata(name="同名", tag=labels, series="旧"), self.root, self.engine)
        app = create_app(self.root, engine=self.engine, inbox=self.root / "inbox")
        self.admin = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost", headers={"X-Naiwa-Admin": "1"}))
        api = public(self.root, engine=self.engine)
        await self.enterAsyncContext(api.router.lifespan_context(api))
        self.api = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=api), base_url="https://localhost/api/v1/"))
        await signup(self.api)
        self.rows = [snapshot(r) for r in await self.items()]

    async def items(self, group="items"):
        return sorted((await self.admin.get("/library")).json()[group], key=lambda r:r["id"])

    async def test_contributors_assign_replace_clear_and_undo(self):
        path = "/batch/contributors"
        a, b, _ = [dict(id=r["id"], digest=r["digest"], previous=r["contributor_id"], contributor_id=1)
                   for r in await self.items()]
        with Session(self.engine) as db, db.begin():
            db.add(User(username="另一位", password_hash="unused"))
        assert (await self.admin.post(path, json={"rows": [a, b]})).json() == {"count": 2}
        assert (await self.api.get("memes/1/people")).json()["contributor"] is None
        assert (await self.api.patch("me", json={"profile_public": True})).status_code == 200
        assert (await self.api.get("users/1")).json()["profile"]["posts"] == 2
        assert (await self.api.get("memes/1/people")).json()["contributor"]["id"] == 1
        assert (await self.admin.post(path, json={"rows": [dict(b, previous=1, contributor_id=2)]})).is_success
        clear = [dict(a, previous=1, contributor_id=None), dict(b, previous=2, contributor_id=None)]
        assert (await self.admin.post(path, json={"rows": clear})).is_success
        assert (await self.api.get("users/1")).json()["profile"]["posts"] == 0
        assert (await self.api.get("memes/1/people")).json()["contributor"] is None
        assert (await self.admin.post(path, json={"rows": [a, dict(b, contributor_id=2)]})).is_success
        assert [r["contributor_id"] for r in await self.items()] == [1, 2, None]
        assert [snapshot(r) for r in await self.items()] == self.rows

    async def test_contributors_reject_whole_batch(self):
        path = "/batch/contributors"
        a, b, _ = [dict(id=r["id"], digest=r["digest"], previous=None, contributor_id=1) for r in self.rows]
        for rows in ([], [a, a], [dict(b, contributor_id=True)], [dict(b, id=0)], [dict(b, previous=-1)],
                     [{k: v for k, v in a.items() if k != "contributor_id"}]):
            assert (await self.admin.post(path, json={"rows": rows})).status_code == 422
        with Session(self.engine) as db, db.begin():
            user = db.get_one(User, 1)
            db.add(User(username="已注销", password_hash="unused", deleted_at=user.created_at))
        for stale in [dict(b, contributor_id=2), dict(b, contributor_id=9999), dict(b, previous=1),
                      dict(b, digest="changed"), dict(b, id=9999)]:
            assert (await self.admin.post(path, json={"rows": [a, stale]})).status_code == 409
        assert (await self.admin.post("/batch", json={"action": "trash", "rows": [self.rows[1]]})).is_success
        assert (await self.admin.post(path, json={"rows": [a, b]})).status_code == 409
        assert all(r["contributor_id"] is None for r in await self.items() + await self.items("trash"))

    async def test_merge_tags_checks_preview_and_undo_restores_order(self):
        change = dict(kind="tag", source="笑", target="经典")
        path = "/vocabulary/merge"
        async def preview():
            return (await self.admin.post(path + "/preview", json=change)).json()
        first = await preview()
        assert first["overlap"] == 1 and [row["id"] for row in first["items"]] == [1, 2]
        assert (await self.admin.post("/batch", json=dict(action="trash", rows=self.rows[:1]))).status_code == 200
        assert (await self.admin.post(path, json=dict(**change, revision=first["revision"]))).status_code == 409
        current = await preview()
        assert current["items"][0]["deleted"]
        result = (await self.admin.post(path, json=dict(**change, revision=current["revision"]))).json()
        assert result["count"] == 2
        assert (await self.items("trash"))[0]["tag"] == (await self.items())[0]["tag"] == ["经典"]
        assert (await self.admin.get("/vocabulary")).json()["tag"] == [dict(name="经典", count=2)]
        body = {"token": result["token"]}
        assert (await self.admin.post(path + "/undo", json=body)).status_code == 200
        assert (await self.items("trash"))[0]["tag"] == ["笑", "经典"]
        assert (await self.items())[0]["tag"] == ["笑"]
        assert (await self.admin.post(path + "/undo", json=body)).status_code == 409

    async def test_category_preview_binds_both_names(self):
        path = "/vocabulary/merge"
        change = dict(kind="tag", source="笑", target="经典")
        revision = (await self.admin.post(path + "/preview", json=change)).json()["revision"]
        rename = dict(kind="tag", name="经典", action="rename", new_name="新")
        assert (await self.admin.post("/vocabulary", json=rename)).status_code == 200
        response = await self.admin.post(path, json={**change, "target": "新", "revision": revision})
        assert response.status_code == 409
        assert (await self.items())[1]["tag"] == ["笑"]

    async def test_merge_series_after_edit_prevents_undo(self):
        await self.admin.post("/vocabulary", json=dict(kind="series", action="create", name="新"))
        change = dict(kind="series", source="旧", target="新")
        path = "/vocabulary/merge"
        for name in ("旧", "不存在"):
            response = await self.admin.post(path + "/preview", json={**change, "target": name})
            assert response.status_code in (409, 422)
        for attempt in range(2):
            revision = (await self.admin.post(path + "/preview", json=change)).json()["revision"]
            result = (await self.admin.post(path, json=dict(**change, revision=revision))).json()
            assert all(row["series"] == "新" for row in await self.items())
            if attempt:
                body = dict(action="edit", rows=[snapshot((await self.items())[0])], add=["改过"])
                assert (await self.admin.post("/batch", json=body)).status_code == 200
            undo = await self.admin.post(path + "/undo", json={"token": result["token"]})
            assert undo.status_code == (409 if attempt else 200)
        assert "改过" in (await self.items())[0]["tag"]
        assert all(row["series"] == "新" for row in await self.items())

    async def test_move_series_uses_preview_and_keeps_source(self):
        path = "/vocabulary/merge"
        await self.admin.post("/vocabulary", json=dict(kind="series", action="create", name="新"))
        pictures = [{k: item[k] for k in ("id", "digest", "name", "tag")} for item in await self.items()]
        change = dict(kind="series", source="旧", target="新", pictures=pictures[:2])
        response = await self.admin.post(path + "/preview", json=change)
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["items"]] == [1, 2]
        confirm = dict(**change, revision=response.json()["revision"])
        rename = dict(kind="series", action="rename", name="新", new_name="已改")
        assert (await self.admin.post("/vocabulary", json=rename)).status_code == 200
        assert (await self.admin.post(path, json=confirm)).status_code == 409
        assert [row["series"] for row in await self.items()] == ["旧"] * 3
        assert "新" not in [s["name"] for s in (await self.admin.get("/vocabulary")).json()["series"]]
        change["target"] = "已改"
        preview = (await self.admin.post(path + "/preview", json=change)).json()
        assert (await self.admin.post(path, json={**confirm, "target": "已改"})).status_code == 409
        result = await self.admin.post(path, json={**change, "revision": preview["revision"]})
        assert result.status_code == 200
        assert [row["series"] for row in await self.items()] == ["已改", "已改", "旧"]
        assert (await self.admin.post(path + "/undo", json={"token": result.json()["token"]})).status_code == 200
        assert [row["series"] for row in await self.items()] == ["旧"] * 3
        all_rows = {**change, "pictures": pictures}
        revision = (await self.admin.post(path + "/preview", json=all_rows)).json()["revision"]
        assert (await self.admin.post(path, json=dict(kind="series", source="旧", target="已改",
                                                       revision=revision))).status_code == 409
        assert (await self.admin.post(path, json={**all_rows, "revision": revision})).status_code == 200
        assert dict(name="旧", count=0) in (await self.admin.get("/vocabulary")).json()["series"]

    async def test_move_and_undo_more_than_5000_pictures(self):
        with Session(self.engine) as db, db.begin():
            source = db.scalar(select(Series.id).where(Series.name == "旧"))
            db.add(Series(name="新"))
            db.execute(insert(ArchiveItem), [
                dict(series_id=source, sha256=f"{i:064x}", width=1, height=1, file_size=1, extension="png")
                for i in range(5001)
            ])
        pictures = [{k: item[k] for k in ("id", "digest", "name", "tag")} for item in (await self.items())[3:]]
        assert len(pictures) == 5001
        change = dict(kind="series", source="旧", target="新", pictures=pictures)
        path = "/vocabulary/merge"
        preview = await self.admin.post(path + "/preview", json=change)
        assert preview.status_code == 200
        result = await self.admin.post(path, json={**change, "revision": preview.json()["revision"]})
        assert result.json()["count"] == 5001
        assert dict(name="新", count=5001) in (await self.admin.get("/vocabulary")).json()["series"]
        undo = await self.admin.post(path + "/undo", json={"token": result.json()["token"]})
        assert undo.json()["count"] == 5001
        assert dict(name="旧", count=5004) in (await self.admin.get("/vocabulary")).json()["series"]

    async def test_batch_atomic_edit(self):
        body: dict[str, object] = dict(action="edit", rows=self.rows[:2], add=["经典", "新"], remove=["笑"])
        assert (await self.admin.post("/batch", json=body)).status_code == 200
        a,b,c = await self.items()
        assert a["tag"] == b["tag"] == ["经典", "新"]
        assert a["series"] == b["series"] == c["series"] == "旧"
        stale = dict(action="edit", rows=[snapshot(a), self.rows[1]], series="新系列")
        assert (await self.admin.post("/batch", json=stale)).status_code == 409
        assert await self.items() == [a,b,c]
        for series in ["系列", None]:
            body = dict(action="edit", rows=[snapshot(r) for r in await self.items()], series=series)
            assert (await self.admin.post("/batch", json=body)).status_code == 200
            assert all(r["series"] == series for r in await self.items())
        assert (await self.admin.post("/batch", json={**body,"rows":[]})).status_code == 422
        assert (await self.api.get("memes?tag=新&tag=经典")).json()["total"] == 2

    async def test_label_gives_every_picture_its_own(self):
        body = dict(action="edit", rows=self.rows, add=["一起"], remove=["笑"], series=None)
        assert (await self.admin.post("/batch", json=body)).status_code == 200
        changed = [snapshot(row) for row in await self.items()]
        back = [{**now, "labels": old["previous"]} for now, old in zip(changed, self.rows)]
        elsewhere = {**back[2], "previous": self.rows[2]["previous"]}
        for status, action, rows in [
            (409, "label", [*back[:2], elsewhere]),
            (422, "label", [*back[:2], changed[2]]),
            (422, "edit", back),
        ]:
            assert (await self.admin.post("/batch", json=dict(action=action, rows=rows))).status_code == status
            assert [snapshot(row) for row in await self.items()] == changed
        assert (await self.admin.post("/batch", json=dict(action="label", rows=back))).status_code == 200
        assert [snapshot(row) for row in await self.items()] == self.rows

    async def test_flagged_files_can_replace_and_relist_without_inference(self):
        from hashlib import sha256

        replacement = raw("4.png")
        headers = {"X-Previous-Digest": self.rows[0]["digest"], "Content-Type": "application/octet-stream"}
        with patch("admin.restore.preview", side_effect=AssertionError("unexpected inference")):
            record_scan(self.root, sha256(replacement).hexdigest(), ["watermark"])
            result = await self.admin.put("/library/1/image", content=replacement, headers=headers)
            assert result.status_code == 200
            assert (await self.api.get("memes/1/image")).content == replacement
            body = {"rows": [snapshot(result.json()), *self.rows[1:]]}
            assert (await self.admin.post("/batch", json={**body, "action": "trash"})).is_success
            (self.root / ".restore" / f"{self.rows[1]['digest']}.json").write_text("{")
            assert (await self.admin.post("/batch", json={**body, "action": "restore"})).is_success
            assert not await self.items("trash")

    async def test_relist_rejects_missing_changed_and_linked_originals_atomically(self):
        rows = self.rows[:2]
        assert (await self.admin.post("/batch", json={"rows": rows, "action": "trash"})).is_success
        path = self.root / "original/2.png"
        original = path.rename(self.root / "saved.png")
        for damage in ("missing", "changed", "symlink"):
            if damage == "changed":
                path.write_bytes(raw("4.png"))
            if damage == "symlink":
                path.unlink()
                try:
                    path.symlink_to(original)
                except OSError:
                    self.skipTest("symlinks unavailable")
            assert (await self.admin.post("/batch", json={"rows": rows, "action": "restore"})).status_code == 409
            assert len(await self.items("trash")) == 2

    async def test_relist_rechecks_first_file_after_hashing_last_image(self):
        from app.services.duplicates import fingerprint

        rows = self.rows[:2]
        assert (await self.admin.post("/batch", json={"rows": rows, "action": "trash"})).is_success
        checked: list[Path] = []

        def changed_file(path):
            checked.append(path)
            if len(checked) == 2:
                checked[0].write_bytes(b"changed")
            return fingerprint(path)

        with patch("admin.manage.fingerprint", side_effect=changed_file):
            result = await self.admin.post("/batch", json={"rows": rows, "action": "restore"})
        assert result.status_code == 409
        assert len(await self.items("trash")) == 2

    async def test_trash_and_restore(self):
        await self.api.put("memes/1/like")
        body = dict(action="trash",rows=self.rows[:1])
        assert (await self.admin.post("/batch", json=body)).status_code == 200
        assert len(await self.items()) == 2
        assert (await self.items("trash"))[0]["deleted"]
        for path in ["memes/1", "memes/1/image", "memes/1/related"]:
            assert (await self.api.get(path)).status_code == 404
        assert not (await self.api.get("me/likes")).json()["total"]
        assert (await self.api.get("tags")).json()["data"] == [{"name":"笑","count":1}]
        assert (await self.admin.post("/batch", json=body)).status_code == 409
        assert (await self.admin.post("/batch", json={**body, "action":"restore"})).status_code == 200
        assert (await self.api.get("me/likes")).json()["liked_ids"] == [1]
        assert (await self.api.get("memes/1/image")).content == raw("1.jpg")

    async def test_rename_and_delete(self):
        for kind,name in [("tag","笑"), ("series","旧")]:
            change = dict(kind=kind, name=name, action="delete")
            assert (await self.admin.post("/vocabulary", json=change)).status_code == 409
            change.update(action="rename",new_name="艺术")
            assert (await self.admin.post("/vocabulary", json=change)).status_code == 200
            for op in ["create","delete"]:
                response = await self.admin.post("/vocabulary", json=dict(action=op,kind=kind,name="闲置"))
                assert response.status_code == 200
        vocab = (await self.admin.get("/vocabulary")).json()
        assert vocab["series"] == [{"name":"艺术","count":3}]
        assert (await self.api.get("memes?tag=艺术&series=艺术")).json()["total"] == 2

    async def test_replace(self):
        await self.api.put("memes/1/like")
        original = (await self.items())[0]
        url = "/library/1/image"
        headers = {"X-Previous-Digest":self.rows[0]["digest"], "Content-Type":"application/octet-stream"}
        for data, status in [(b"invalid",422),(raw("2.png"),409),(raw("4.png"),200),(raw("5.jpg"),409)]:
            assert (await self.admin.put(url, content=data, headers=headers)).status_code == status
        assert (await self.api.get("memes/1/image")).content == raw("4.png")
        assert (self.root/"original/1.jpg").read_bytes() == raw("1.jpg")
        row = (await self.items())[0]
        assert row["tag"] == ["笑","经典"] and row["likes"] == 1 and row["series"] == "旧"
        assert row["filename"].endswith(".png")
        assert row["name"] == "同名" and row["created_at"] == original["created_at"]
        with Image.open(BytesIO(raw("4.png"))) as image:
            assert (row["width"], row["height"]) == image.size
        assert (await self.api.get("me/likes")).json()["liked_ids"] == [1]

    async def test_replace_preserves_previous_image_when_precomputation_fails(self):
        if self.engine.dialect.name != "postgresql":
            self.skipTest("仅真实图库启用双模型")
        headers = {"X-Previous-Digest": self.rows[0]["digest"], "Content-Type": "application/octet-stream"}
        with patch("admin.manage.precompute", side_effect=PrecomputeError("模型不可用")) as worker:
            response = await self.admin.put("/library/1/image", content=raw("4.png"), headers=headers)
            assert response.status_code == 503
            worker.assert_called_once()
        assert (await self.api.get("memes/1/image")).content == raw("1.jpg")
        assert (await self.items())[0]["digest"] == self.rows[0]["digest"]

    async def test_replace_forgets_what_the_old_picture_looked_like(self):
        async def related(item_id):
            return [row["id"] for row in (await self.api.get(f"memes/{item_id}/related")).json()["data"]]

        with Session(self.engine) as db, db.begin():
            db.add_all(SimilarMeme(meme_id=a, similar_id=b, position=n) for a, b, n in [(1, 3, 0), (3, 1, 0), (3, 2, 1)])
        assert (await related(1), await related(3)) == ([3], [1, 2])
        headers = {"X-Previous-Digest": self.rows[0]["digest"], "Content-Type": "application/octet-stream"}
        assert (await self.admin.put("/library/1/image", content=raw("4.png"), headers=headers)).status_code == 200
        assert (await related(1), await related(3)) == ([2, 3], [2])

    async def test_avatars_and_admin_scope(self):
        response = await self.admin.post("/avatars?name=笑",content=raw("1.jpg"),
                                         headers={"Content-Type":"application/octet-stream"})
        assert response.status_code == 200
        image = await self.admin.get("/avatars/1/image")
        with Image.open(BytesIO(image.content)) as im:
            assert im.size == (256,256)
        assert (await self.admin.put("/avatars/1",json={"active":False})).status_code == 200
        assert (await self.admin.get("/avatars")).json()[0]["active"] is False
        assert (await self.api.get("avatars")).json()["data"] == []
        assert (await self.api.post("avatars")).status_code == 405
        assert (await self.api.put("avatars/1", json={"active": True})).status_code == 404
        for path in ["vocabulary", "batch"]:
            assert (await self.api.get(path)).status_code == 404
        assert (await self.admin.post("/batch",headers={"Origin":"https://example.org"})).status_code == 403
