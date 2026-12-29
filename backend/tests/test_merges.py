"""Round trips through the local and public APIs on the same isolated schema."""
import asyncio
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from admin import merge_state
from admin.restore import preview as preview_image
from admin.server import create_app as create_admin
from app.main import create_app
from app.models import ArchiveItem as Item, DuplicateCandidate, MemeMerge, MergeLike, User, UserLike
from app.services.duplicates import active_images
from app.services.ingest import Metadata, _store_approved as ingest
from app.services.labels import set_labels
from scripts import migration, storage_check
from scripts.migration_preview import compare
from tests.auth_helpers import PASSWORD, signup
from tests.stores import store, clean_scan, record_scan
from tests.test_ingest import sample
from tests.test_live_api import client


class TestMerges(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("admin.restore.preview", side_effect=clean_scan))
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.engine = self.enterContext(store(self.root))
        self.images = [sample((size, 180)) for size in (250, 800, 970)]
        for i, raw in enumerate(self.images, 1):
            meta = Metadata(name=str(i), tag=["经典", str(i)])
            assert ingest(raw, meta, self.root, self.engine).id == i
        app = create_app(self.root, engine=self.engine)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.api = await self.enterAsyncContext(client(app))
        self.inbox = self.root / "inbox"
        admin = create_admin(self.root, engine=self.engine, inbox=self.inbox)
        self.local = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=admin), base_url="http://127.0.0.1:8765",
            headers={"X-Naiwa-Admin": "1"}))

    async def request(self, path="/merges", **data):
        if path == "/merges":
            data.setdefault("ids", [2, 1])
        response = await self.local.post(path + "/preview", json=data)
        assert response.status_code == 200, response.text
        return {**data, "revision": response.json()["revision"], "operation_id": uuid4().hex}

    async def run_action(self, path="/merges", **data):
        body = await self.request(path, **data)
        result = await self.local.post(path, json=body)
        assert result.status_code == 200, result.text
        assert (await self.local.post(path, json=body)).json() == result.json()
        return result.json()

    def vote_times(self):
        with Session(self.engine) as db:
            return {(v.meme_id, v.user_id): v.created_at for v in db.scalars(select(UserLike))}

    async def test_round_trip_and_aliases(self):
        await signup(self.api)
        with Session(self.engine) as db, db.begin():
            db.add_all(User(username="同名", password_hash="!") for _ in range(2))
            db.flush()
            for i, legacy, users in [(1, 10, (1, 2)), (2, 5, (1, 3))]:
                image = db.get_one(Item, i)
                image.legacy_likes, image.likes = legacy, legacy + len(users)
                for uid in users:
                    db.add(UserLike(meme_id=i, user_id=uid, created_at=datetime(2025, 1, i, tzinfo=timezone.utc)))
        before = self.vote_times()
        result = await self.run_action()
        with Session(self.engine) as db:
            assert [key for key, _ in active_images(db)] == [1, 3]
        assert result["overlap"] == 1 and result["after"]["likes"] == 18
        assert result["after"]["tag"] == ["经典", "1", "2"]
        assert self.vote_times()[1, 1] == before[2, 1]
        for path in ("", "/image?size=320&download=true", "/related?limit=2"):
            response = await self.api.get("memes/2" + path)
            assert response.status_code == 307 and response.headers["location"] == "/api/v1/memes/1" + path
        assert (await self.api.get("memes/1/image")).content == self.images[1]
        assert (await self.api.get("memes?q=2")).json()["data"][0]["id"] == 1
        assert (await self.api.get("memes?mode=text&q=NW-000002")).json()["data"][0]["id"] == 1
        assert (await self.api.get("memes?sort=likes")).json()["total"] == 2
        assert (await self.api.get("tags")).json()["data"][0]["count"] == 2
        assert (await self.api.get("me/likes")).json()["liked_ids"] == [1]
        for method in ("PUT", "DELETE"):
            response = await self.api.request(method, "memes/2/like")
            assert response.status_code == 409 and response.json()["error"]["target_id"] == 1
        assert (await self.api.put("memes/1/like")).json()["data"]["likes"] == 18
        library = (await self.local.get("/library")).json()
        assert len(library["items"]) == 2 and not library["trash"]
        assert (await self.local.get("/library/2/merges")).json()["total"] == 1
        assert (await self.local.get("/library/2/image")).status_code == 404
        assert ingest(self.images[0], Metadata(), self.root, self.engine).id == 1
        await self.run_action("/merges/1/undo")
        assert self.vote_times() == before
        assert (await self.api.get("memes?mode=text&q=NW-000002")).json()["data"][0]["id"] == 2
        for i, likes in ((1, 12), (2, 7)):
            assert (await self.api.get(f"memes/{i}")).json()["data"]["likes"] == likes
            assert (await self.api.get(f"memes/{i}/image")).content == self.images[i-1]

    async def test_undo_checks_the_hidden_original_even_when_the_merge_swapped_files(self):
        await self.run_action(target_id=1, media_id=2)
        path = "/merges/1/undo"
        hidden = sha256(self.images[0]).hexdigest()
        with patch("admin.restore.preview", preview_image), patch.dict(
            "os.environ", NAIWA_YOLO_MODELS=str(self.root / "missing-models")
        ):
            body = await self.request(path)
            assert (await self.local.post(path, json=body)).status_code == 503
            record_scan(self.root, hidden, ["watermark"])
            blocked = await self.local.post(path, json=body)
            assert blocked.status_code == 409, blocked.text
            assert (await self.api.get("memes/2/image")).status_code == 307
            assert (await self.api.get("memes/1/image")).content == self.images[1]
            record_scan(self.root, hidden)
            assert (await self.local.post(path, json=body)).status_code == 200
            assert (await self.api.get("memes/1/image")).content == self.images[0]

    async def test_stack_and_changed_votes(self):
        await signup(self.api)
        await self.api.put("memes/2/like")
        await self.run_action()
        await self.run_action(ids=[1, 3])
        for path, body in [("/merges/1/undo/preview", {}), ("/merges/preview", {"ids": [2, 3]})]:
            assert (await self.local.post(path, json=body)).status_code == 409
        await self.api.delete("memes/1/like")
        await self.api.put("memes/1/like")
        expected = self.vote_times()
        assert list(expected) == [(1, 1)]
        await self.run_action("/merges/2/undo")
        assert (await self.api.get("memes/1/image")).content == self.images[1]
        await self.run_action("/merges/1/undo")
        assert self.vote_times() == expected

    async def test_existing_target_takes_priority_over_lower_id(self):
        await self.run_action(ids=[2, 3])
        path = "/merges/preview"
        for ids in ([1, 2], [2, 1]):
            preview = (await self.local.post(path, json={"ids": ids})).json()
            assert preview["target"]["id"] == 2 and preview["target_locked"]
        assert (await self.local.post(path, json={"ids": [1, 2], "target_id": 1})).status_code == 409
        result = await self.run_action(ids=[1, 2], media_id=1)
        assert result["target_id"] == 2 and result["source_id"] == 1
        await self.run_action("/merges/2/undo")
        await self.run_action("/merges/1/undo")
        preview = (await self.local.post(path, json={"ids": [2, 1]})).json()
        assert preview["target"]["id"] == 1 and not preview["target_locked"]

    async def test_two_active_targets_cannot_be_merged(self):
        ingest(sample((440, 350)), Metadata(), self.root, self.engine)
        await self.run_action(ids=[1, 2])
        await self.run_action(ids=[3, 4])
        assert (await self.local.post("/merges/preview", json={"ids": [1, 3]})).status_code == 409

    async def test_account_deletion_and_unlike(self):
        await signup(self.api)
        for item in [1, 2]:
            await self.api.put(f"memes/{item}/like")
        await self.run_action()
        await self.api.delete("memes/1/like")
        await self.run_action("/merges/1/undo")
        assert not self.vote_times()
        await self.api.put("memes/2/like")
        await self.run_action()
        result = await self.api.request("DELETE", "me", json={"current_password": PASSWORD})
        assert result.status_code == 200
        with Session(self.engine) as db:
            assert db.scalar(select(func.count()).select_from(MergeLike)) == 0
        await self.run_action("/merges/2/undo")
        assert not self.vote_times()

    async def test_conflicts_and_later_edits(self):
        with Session(self.engine) as db, db.begin():
            for i in (1, 2):
                set_labels(db, db.get_one(Item, i), [str(i)], str(i))
        conflict = await self.request()
        assert (await self.local.post("/merges", json=conflict)).status_code == 409
        await self.run_action(target_id=2, media_id=1, metadata={"series": "新"})
        with Session(self.engine) as db, db.begin():
            item = db.get_one(Item, 2)
            item.name = "新名字"
            set_labels(db, item, item.tag + ["追加"], item.series)
        path = "/merges/1/undo"
        response = (await self.local.post(path + "/preview", json={})).json()
        assert response["conflicts"] == ["name"] and not response["can_undo"]
        assert (await self.local.post(path, json=await self.request(path))).status_code == 409
        result = await self.run_action(path, resolve={"name": "current"})
        assert result["target"]["name"] == "新名字"
        assert result["target"]["tag"] == ["2", "追加"] and result["target"]["series"] == "2"

    async def test_candidate_guard_and_stale_revision(self):
        path = "/duplicates/1/merge"
        with Session(self.engine) as db, db.begin():
            db.add(DuplicateCandidate(a_id=1, b_id=2, a_digest=db.get_one(Item, 1).sha256,
                   b_digest=db.get_one(Item, 2).sha256, score=.99, model_version="test", active=True,
                   revision="a"*32, status="pending", detected_at=datetime.now(timezone.utc)))
        assert (await self.local.post(path + "/preview", json={})).status_code == 409
        await self.local.post("/duplicates/1/confirm", json={"revision": "a"*32})
        stale = await self.request(path)
        await signup(self.api)
        await self.api.put("memes/1/like")
        assert (await self.local.post(path, json=stale)).status_code == 409
        assert (await self.local.get("/merges")).json()["total"] == 0
        body = await self.request(path)
        results = await asyncio.gather(*(self.local.post(path, json=body) for _ in range(3)))
        assert all(r.status_code == 200 and r.json()["id"] == 1 for r in results)
        assert (await self.local.post(path, json={**body, "media_id": 1})).status_code == 409
        assert (await self.local.get("/duplicates/1")).status_code == 404
        assert (await self.local.get("/merges")).json()["total"] == 1

    async def replace_borrowed_image(self):
        result = await self.run_action(target_id=1, media_id=2)
        digest = result["after"]["media"]["sha256"]
        response = await self.local.put("/library/1/image", content=sample((510, 120)), headers={
            "Content-Type": "application/octet-stream", "X-Previous-Digest": digest})
        assert response.status_code == 200
        return digest

    async def test_borrowed_history_has_one_physical_owner(self):
        before = migration.export(self.engine, self.root, "before")
        digest = await self.replace_borrowed_image()
        after = migration.export(self.engine, self.root, "after")
        assert compare(after, before)["base_issues"] == []
        assert [item.id for item in after.items if digest in item.previous] == [2]
        (self.root / "original/2.png").unlink()
        damaged = migration.export(self.engine, self.root, "damaged")
        assert [item.id for item in damaged.items if item.incomplete_history] == [2]

    async def test_check_media_needed_to_undo_merge(self):
        await self.replace_borrowed_image()
        report = storage_check.scan(self.root, self.engine)
        assert not report.errors and report.history == 3
        (self.root / "320/2.png").unlink()
        (self.root / "original/2.png").write_bytes(self.images[0])
        errors = {(e.code, e.path) for e in storage_check.scan(self.root, self.engine).errors}
        assert ("missing_preview", "320/2.png") in errors
        assert ("hash_mismatch", "original/2.png") in errors

    async def test_two_live_versions_do_not_hide_a_missing_original(self):
        response = await self.local.put("/library/1/image", content=sample((401, 120)), headers={
            "Content-Type": "application/octet-stream", "X-Previous-Digest": sha256(self.images[0]).hexdigest()})
        assert response.status_code == 200
        await self.replace_borrowed_image()
        intact = migration.export(self.engine, self.root, "intact")
        assert not intact.items[0].incomplete_history
        (self.root / "original/1.png").unlink()
        damaged = migration.export(self.engine, self.root, "damaged")
        assert [item.id for item in damaged.items if item.incomplete_history] == [1]

    async def test_replacement_does_not_release_original_or_get_overwritten(self):
        result = await self.run_action()
        replacement = sample((510, 120))
        response = await self.local.put("/library/1/image", content=replacement, headers={
            "Content-Type": "application/octet-stream", "X-Previous-Digest": result["after"]["media"]["sha256"]})
        assert response.status_code == 200
        assert (await self.api.get("memes/1/image")).content == replacement
        assert ingest(self.images[1], Metadata(), self.root, self.engine).id == 1
        path = "/merges/1/undo"
        assert (await self.local.post(path + "/preview", json={})).json()["conflicts"] == ["media"]
        await self.run_action(path, resolve={"media": "current"})
        assert (await self.api.get("memes/1/image")).content == replacement
        assert (await self.api.get("memes/2/image")).content == self.images[1]
        assert ingest(self.images[1], Metadata(), self.root, self.engine).id == 2

    async def test_restoring_borrowed_media_preserves_its_owner_after_undo(self):
        await self.run_action(media_id=2)
        original = self.images[1]
        restored = sample((1100, 420))
        headers = {"Content-Type": "application/octet-stream", "X-Previous-Digest": sha256(original).hexdigest()}
        with patch("admin.restore.read_preview", return_value=restored):
            result = await self.local.put("/library/1/image", params={"restored": sha256(restored).hexdigest()},
                                          content=restored, headers=headers)
        assert result.status_code == 200
        assert ingest(original, Metadata(), self.root, self.engine).id == 1
        await self.run_action("/merges/1/undo", resolve={"media": "current"})
        assert (await self.api.get("memes/1/image")).content == restored
        assert (await self.api.get("memes/2/image")).content == original
        assert (await self.local.post("/inspect", content=original, headers=headers)).json()["existing"]["id"] == 2
        assert ingest(original, Metadata(), self.root, self.engine).id == 2
        other = sample((540, 240))
        assert (await self.local.put("/library/2/image", content=other, headers=headers)).status_code == 200
        headers["X-Previous-Digest"] = sha256(other).hexdigest()
        assert (await self.local.put("/library/2/image", content=original, headers=headers)).status_code == 200

    async def test_inbox_tracks_restored_and_replaced_originals_across_merge(self):
        original, restored = sample((420, 260)), sample((900, 300))
        item = ingest(restored, Metadata(), self.root, self.engine, previous=original)
        headers = {"Content-Type": "application/octet-stream", "X-Previous-Digest": sha256(restored).hexdigest()}
        result = await self.local.put(f"/library/{item.id}/image", content=sample((990, 320)), headers=headers)
        assert result.status_code == 200
        self.inbox.mkdir()
        (self.inbox / "original.png").write_bytes(original)
        (self.inbox / "restored.png").write_bytes(restored)

        async def check(owner):
            pictures = (await self.local.get("/inbox")).json()["pictures"]
            assert len(pictures) == 2
            assert all(p["state"] == "accepted" and p["meme"] == owner for p in pictures)

        await check(item.id)
        merged = await self.run_action(ids=[1, item.id], media_id=item.id)
        await check(1)
        headers["X-Previous-Digest"] = merged["after"]["media"]["sha256"]
        result = await self.local.put("/library/1/image", content=sample((600, 400)), headers=headers)
        assert result.status_code == 200
        await check(1)
        await self.run_action("/merges/1/undo", resolve={"media": "before"})
        await check(item.id)

    async def test_new_vote_revokes_old_undo_preview_and_survives(self):
        await signup(self.api)
        await self.run_action()
        path = "/merges/1/undo"
        old = await self.request(path)
        assert (await self.api.put("memes/1/like")).status_code == 200
        assert (await self.local.post(path, json=old)).status_code == 409
        await self.run_action(path)
        assert list(self.vote_times()) == [(1, 1)]
        assert (await self.local.post(path, json=old)).status_code == 409

    async def test_guards_and_concurrent_merge_and_vote(self):
        body = await self.request()
        demo = create_admin(self.root, engine=self.engine, duplicate_review=False)
        async with AsyncClient(transport=ASGITransport(app=demo), base_url="http://localhost:8765") as client:
            assert (await client.post("/merges", headers={"X-Naiwa-Admin": "1"}, json=body)).status_code in (404, 405)
        assert (await self.api.post("merges", json=body)).status_code == 404
        denied = await self.local.post("/merges", headers={"X-Naiwa-Admin": "0"}, json=body)
        assert denied.status_code == 403
        await signup(self.api)
        first, second = await asyncio.gather(self.local.post("/merges", json=body), self.api.put("memes/2/like"))
        assert (first.status_code, second.status_code) in {(200, 409), (409, 200)}
        if first.status_code == 200:
            assert not self.vote_times()
        else:
            assert list(self.vote_times()) == [(2, 1)]
            await self.run_action()
            assert list(self.vote_times()) == [(1, 1)]
        assert (await self.local.post("/merges/preview", json={"ids": [1, 3], "target_id": 3})).status_code == 409

    async def test_no_partial_writes_or_missing_media(self):
        await signup(self.api)
        await self.api.put("memes/2/like")
        before = self.vote_times()
        body = await self.request()
        original = merge_state.apply_pair

        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("injected")

        with patch.object(merge_state, "apply_pair", fail):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                await self.local.post("/merges", json=body)
        with Session(self.engine) as db:
            assert db.scalar(select(MemeMerge)) is None
        assert self.vote_times() == before
        assert (await self.api.get("memes/1/image")).content == self.images[0]
        (self.root / "original/2.png").write_bytes(b"corrupt")
        assert (await self.local.post("/merges", json=body)).status_code == 409
        assert self.vote_times() == before
