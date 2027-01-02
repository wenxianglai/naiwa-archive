"""Local-only collection operations. No routes are mounted on the public application."""
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Body, Header, HTTPException
from fastapi.responses import FileResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from sqlalchemy import delete, func, or_, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, joinedload, raiseload

from app.models import ArchiveItem as Item, Avatar, MemeTag, RestoreSource, Series, SimilarMeme, Tag, User
from app.schemas.archive import Label
from app.services.archive import ordered_tags
from app.services.duplicates import fingerprint
from app.services.explore_features import PrecomputeError, feature_directory, precompute
from app.services.ingest import Metadata, decode, lock_writes, matches_image, prepare, publish, reserved_media
from app.services.labels import resolve, assign_labels


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Snapshot(Command):
    id: PositiveInt
    digest: str
    previous: Metadata
    labels: Metadata | None = None  # What "label" gives to this picture. The name stays as it is.


class Batch(Command):
    rows: list[Snapshot] = Field(min_length=1, max_length=5000)
    action: Literal["edit", "label", "trash", "restore"]
    add: list[Label] = []
    remove: list[Label] = []
    # Omitted means unchanged, explicit null means clear.
    series: Label | None = None


RecordID = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]


class CreditChange(Command):
    id: RecordID
    digest: str
    previous: RecordID | None
    contributor_id: RecordID | None  # 只有显式传 null 才取消归属


class Credits(Command):
    rows: list[CreditChange] = Field(min_length=1, max_length=5000)


class Vocabulary(Command):
    kind: Literal["tag", "series"]
    action: Literal["create", "rename", "delete"]
    name: Label
    new_name: Label | None = None


class AvatarChange(Command):
    active: bool


def as_utc(value: datetime) -> datetime:
    """SQLite gives naive datetimes that mean UTC; PostgreSQL gives aware ones. Normalize both."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def to_iso(value: datetime) -> str:
    return as_utc(value).isoformat()


def library_query(db: Session):
    return (select(Item, User.username, ordered_tags(db))
            .outerjoin(User, (User.id == Item.contributor_id) & User.deleted_at.is_(None))
            .options(joinedload(Item.collection), raiseload("*")))


def describe(row: Item, tags: list[str] | None = None) -> dict:
    return {**row.as_meme(tags).model_dump(mode="json"),
            "contributor_id": row.contributor_id,
            "extension": row.extension, "digest": row.sha256, "deleted": row.deleted_at is not None,
            "filename": Path(row.media_key("original")).name, "bytes": row.file_size}


def _original(root: Path, item: Item, *, verify: bool) -> tuple[Path, int, int, int, int]:
    path = root / item.media_key("original")
    try:
        if (path.parent != root / "original" or path.parent.is_symlink() or path.is_symlink()
                or not path.is_file()):
            raise ValueError
        stat = path.stat()
        if verify and fingerprint(path) != item.sha256:
            raise ValueError
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "原图缺失或已改变，请刷新后重试") from exc
    return path, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@contextmanager
def validated_image():
    try:
        yield
    except PrecomputeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombWarning,
            Image.DecompressionBombError) as exc:
        raise HTTPException(422, "请选择完整的静态 JPEG 或 PNG") from exc


def prepare_restored(root: Path, directory: Path, items: Iterable[Item]) -> None:
    with validated_image():
        for item in items:
            precompute(root / item.media_key("original"), item.sha256, item.extension, directory=directory)


def routes(root: Path, engine: Engine, *, replacing: Callable[[str], AbstractContextManager], demo: bool = False):
    router = APIRouter()

    @router.post("/batch/contributors")
    def set_contributors(change: Credits):
        # 撤销时每张图可能要恢复给不同的人，整批校验通过后再写入。
        changes = {row.id: row for row in change.rows}
        if len(changes) != len(change.rows):
            raise HTTPException(422, "请勿重复提交同一张图片")
        targets = {row.contributor_id for row in change.rows if row.contributor_id is not None}
        with Session(engine) as db, db.begin():
            lock_writes(db)
            if targets:
                users = db.scalars(select(User.id).where(User.id.in_(targets), User.deleted_at.is_(None))
                                   .order_by(User.id).with_for_update())
                if set(users) != targets:
                    raise HTTPException(409, "投稿人不存在或已注销，请刷新后重试")
            items = db.scalars(select(Item).options(raiseload("*")).where(Item.id.in_(changes), Item.visible())
                               .order_by(Item.id).with_for_update()).all()
            if len(items) != len(changes):
                raise HTTPException(409, "有图片已下架、合并或不存在，请刷新后重试")
            for item in items:
                row = changes[item.id]
                if item.sha256 != row.digest or item.contributor_id != row.previous:
                    raise HTTPException(409, f"NW-{item.id:06d} 的图片或投稿人已改变，本次未保存，请刷新后重试")
            for item in items:
                item.contributor_id = changes[item.id].contributor_id
            return {"count": len(items)}

    @router.post("/batch")
    def batch(change: Batch):
        previous = {r.id: r for r in change.rows}
        given = {r.id: r.labels for r in change.rows if r.labels is not None}
        if (len(previous) != len(change.rows) or set(change.add).intersection(change.remove)
                or len(given) != (len(change.rows) if change.action == "label" else 0)
                or (change.action != "edit" and change.model_fields_set - {"action", "rows"})):
            raise HTTPException(422, "请检查重复编号、冲突的标签或多余的操作")
        if change.action == "restore":
            # Hash large batches outside the write lock, then recheck the files and rows under it.
            with Session(engine) as db:
                trashed = db.scalars(select(Item).where(Item.id.in_(previous), Item.deleted_at.is_not(None),
                                                        Item.merged_into_id.is_(None),
                                                        Item.review_pending.is_(False))).all()
            if len(trashed) != len(previous) or any(row.sha256 != previous[row.id].digest for row in trashed):
                raise HTTPException(409, "档案已改变，请刷新后重试")
            originals = {row.id: _original(root, row, verify=True) for row in trashed}
            if not demo and (directory := feature_directory()):
                prepare_restored(root, directory, trashed)
        with Session(engine) as db, db.begin():
            lock_writes(db)
            items = db.scalars(select(Item).where(Item.id.in_(previous)).order_by(Item.id)
                               .with_for_update()).all()
            if len(items) != len(previous):
                raise HTTPException(409, "档案数量已改变，请刷新后重试")
            for row in items:
                old = previous[row.id]
                if (row.merged_into_id is not None or row.review_pending
                        or (row.deleted_at is not None) != (change.action == "restore")
                        or row.sha256 != old.digest or row.tag != old.previous.tag
                        or row.series != old.previous.series):
                    raise HTTPException(409, f"NW-{row.id:06d} 已经在别的窗口改过，所以这次一张也没有改。请刷新页面再试")
                if change.action == "restore" and _original(root, row, verify=False) != originals[row.id]:
                    raise HTTPException(409, "原图已改变，请刷新后重试")
            now = datetime.now(timezone.utc)
            if change.action == "edit":
                labels = resolve(db, Tag, list(set(change.add)))
                series = resolve(db, Series, [change.series])[change.series] if change.series else None
            elif change.action == "label":
                labels = resolve(db, Tag, list({name for target in given.values() for name in target.tag}))
                collections = resolve(db, Series, list({target.series for target in given.values() if target.series}))
            for row in items:
                if change.action == "edit":
                    kept = [link.label for link in row.labels if link.label.name not in change.remove]
                    mapping = {label.name: label for label in kept}
                    mapping.update((name, labels[name]) for name in change.add)
                    assign_labels(row, list(mapping.values()),
                                  series if "series" in change.model_fields_set else row.collection)
                elif change.action == "label":
                    target = given[row.id]
                    assign_labels(row, [labels[name] for name in target.tag], collections.get(target.series))
                else:
                    row.deleted_at = now if change.action == "trash" else None
            return {"count": len(items)}

    @router.get("/vocabulary")
    def vocabulary():
        with Session(engine) as db:
            def entries(model, reference):
                stmt = (select(model.name, func.count(reference)).outerjoin(reference.class_,
                        model.id == reference).group_by(model.id, model.name).order_by(model.name))
                return [{"name": name, "count": count} for name, count in db.execute(stmt)]
            return {"tag": entries(Tag, MemeTag.tag_id), "series": entries(Series, Item.series_id)}

    @router.post("/vocabulary")
    def update(change: Vocabulary):
        model, ref, query = ((Tag, MemeTag.tag_id, select(Tag)) if change.kind == "tag"
                             else (Series, Item.series_id, select(Series)))
        with Session(engine) as db, db.begin():
            lock_writes(db)
            row = db.scalar(query.where(model.name == change.name).with_for_update())
            if change.action == "create":
                if row:
                    raise HTTPException(409, "名称已存在")
                db.add(model(name=change.name))
            elif not row:
                raise HTTPException(409, "名称已改变，请刷新")
            elif change.action == "rename":
                if not change.new_name:
                    raise HTTPException(422, "请输入新名称")
                if db.scalar(select(model.id).where(model.name == change.new_name)):
                    raise HTTPException(409, "名称已存在，请选择其他名称")
                row.name = change.new_name
            else:
                if db.scalar(select(ref).where(ref == row.id).limit(1)):
                    raise HTTPException(409, "还有图片在用这个名字，已下架的也算，所以删不掉")
                db.delete(row)
            return {"ok": True}

    def current_item(db: Session, item_id: int, expected: str, *, lock: bool) -> Item:
        item = db.get(Item, item_id, with_for_update=lock)
        if item is None or item.merged_into_id is not None or item.deleted_at is not None:
            raise HTTPException(404, "找不到这张图片")
        if item.sha256 != expected:
            raise HTTPException(409, "图片已被替换，请刷新后重试")
        return item

    @router.put("/library/{item_id}/image")
    def replace(item_id: int, x_previous_digest: str = Header(), restored: str | None = None,
                raw: bytes = Body(media_type="application/octet-stream")):
        digest = sha256(raw).hexdigest()
        if restored is not None and restored != digest:
            raise HTTPException(409, "修复图已改变，请重新预览")
        if restored is not None:
            from admin.checks import read_original
            from admin.restore import read_repair

            # 在准备缩图、获取写锁之前比较像素。写入时再核对原图和预览。
            with Session(engine) as db:
                item = current_item(db, item_id, x_previous_digest, lock=False)
                _original(root, item, verify=False)
                source = read_original(root, item)
            if source is None:
                raise HTTPException(409, "原图缺失或已改变，请刷新后重试")
            read_repair(root, x_previous_digest, restored, source)
        with validated_image():
            new, files = prepare(raw, digest)
            if engine.dialect.name == "postgresql":
                precompute(raw, digest, new.extension)
        with replacing(digest), Session(engine) as db, db.begin():
            lock_writes(db)
            item = current_item(db, item_id, x_previous_digest, lock=True)
            if restored is not None:
                from admin.restore import read_preview

                _original(root, item, verify=True)
                read_preview(root, x_previous_digest, restored)
            reserved = reserved_media().subquery()
            if (digest == item.sha256
                    or db.scalar(select(reserved.c.target_id).where(reserved.c.digest == digest))
                    or db.scalar(select(Item.id).where(Item.id != item_id, matches_image(digest)))):
                raise HTTPException(409, "馆里已经有这张图片了，已下架的也算")
            if restored and db.get(RestoreSource, item.sha256) is None:
                db.add(RestoreSource(sha256=item.sha256, meme_id=item.media_owner_id or item.id))
            for attr in ("sha256", "extension", "width", "height", "file_size"):
                setattr(item, attr, getattr(new, attr))
            # Previous files stay readable for in-flight requests and recovery.
            item.media_owner_id = None
            item.media_version = uuid4().hex
            # 换图后，无论作为原图还是推荐图，旧排名都失效。
            db.execute(delete(SimilarMeme).where(or_(SimilarMeme.meme_id == item_id, SimilarMeme.similar_id == item_id)))
            publish(root, item, files)
            return describe(item)

    @router.get("/avatars")
    def avatars():
        with Session(engine) as db:
            return [{"id": a.id, "name": a.name, "active": a.is_active}
                    for a in db.scalars(select(Avatar).order_by(Avatar.sort_order, Avatar.id))]

    @router.get("/avatars/{avatar_id}/image")
    def avatar_image(avatar_id: int):
        with Session(engine) as db:
            avatar = db.get(Avatar, avatar_id)
            if avatar:
                path = root / "avatars" / avatar.filename
                if path.is_file() and path.resolve().is_relative_to(root.resolve()):
                    return FileResponse(path, media_type="image/png")
            raise HTTPException(404, "找不到头像")

    @router.post("/avatars")
    def add_avatar(name: Label, raw: bytes = Body(media_type="application/octet-stream")):
        with validated_image():
            _, picture = decode(raw)
            with picture, picture.convert("RGBA") as rgba, ImageOps.fit(rgba, (256, 256)) as square:
                square.info.clear()
                output = BytesIO()
                square.save(output, format="PNG")
        with Session(engine) as db, db.begin():
            lock_writes(db)
            avatar = Avatar(name=name, filename=uuid4().hex + ".png", is_active=True)
            db.add(avatar)
            db.flush()
            folder = root / "avatars"
            folder.mkdir(exist_ok=True, parents=True)
            with (folder / avatar.filename).open("xb") as f:
                f.write(output.getvalue())
            return {"id": avatar.id}

    @router.put("/avatars/{avatar_id}")
    def activate(avatar_id: int, change: AvatarChange):
        with Session(engine) as db, db.begin():
            lock_writes(db)
            row = db.get(Avatar, avatar_id)
            if row is None:
                raise HTTPException(404, "找不到头像")
            row.is_active = change.active
            return {"active": row.is_active}

    return router
