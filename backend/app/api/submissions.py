"""私有投稿箱。待审图随数据库备份，不放进公开媒体目录。"""
from base64 import b64encode
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from threading import BoundedSemaphore

from fastapi import APIRouter, Body, Query, Request
from PIL import Image
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, undefer

from app.api.input_limits import MAX_SUBMISSION_BYTES, PublicRoute
from app.models import ArchiveItem, Submission, SubmissionStatus
from app.schemas.archive import Failure
from app.services import accounts as auth
from app.services.rate_limits import PUBLISH, check_throttle
from app.services.ingest import decode, lock_writes, matches_image, preview

slots = BoundedSemaphore(2)
router = APIRouter(prefix="/api/v1/me", tags=["投稿"], route_class=PublicRoute, responses={
    401: {"model": Failure, "description": "请先登录"},
    403: {"model": Failure, "description": "来源不允许"},
    422: {"model": Failure, "description": "参数或图片无效"},
})


class Receipt(BaseModel):
    id: int
    status: SubmissionStatus
    created_at: datetime
    reviewed_at: datetime | None
    reason: str | None
    meme_id: int | None
    name: str | None
    thumbnail: str | None


class History(BaseModel):
    data: list[Receipt]
    next_before: int | None


def receipt(row: Submission, name: str | None = None, picture: int | None = None):
    def utc(value):
        return value.replace(tzinfo=timezone.utc) if value and not value.tzinfo else value

    return Receipt(
        id=row.id, status=row.status, created_at=utc(row.created_at), reviewed_at=utc(row.reviewed_at),
        reason=row.reason, meme_id=picture, name=name,
        thumbnail="data:image/jpeg;base64," + b64encode(row.thumbnail).decode("ascii") if row.thumbnail else None,
    )


def sanitize(raw: bytes):
    try:
        with slots:
            with Image.open(BytesIO(raw), formats=("JPEG", "PNG")) as header:
                if header.width * header.height > 12_000_000 or max(header.size) > 8192:
                    raise auth.AccountError(422, "INVALID_ARGUMENT", "图片请控制在 1200 万像素内，长边不超过 8192 像素")
            extension, image = decode(raw)
            with image:
                # 重新编码，丢弃 EXIF 定位、文本块和尾部附加内容。
                clean = preview(image, extension, max(image.size))
                if len(clean) > MAX_SUBMISSION_BYTES:
                    raise auth.AccountError(422, "INVALID_ARGUMENT", "处理后图片超过 5 MB，请压缩后重试")
                return clean, preview(image, "jpg", 120), image.size
    except (OSError, ValueError, SyntaxError, OverflowError, Image.DecompressionBombWarning,
            Image.DecompressionBombError) as exc:
        raise auth.AccountError(422, "INVALID_ARGUMENT", "请上传完整的静态 JPEG 或 PNG 图片") from exc


@router.post("/submissions", summary="提交一张图片等待审核", max_body_size=MAX_SUBMISSION_BYTES, responses={
    409: {"model": Failure, "description": "重复图片"},
    413: {"model": Failure, "description": "图片超过 5 MB"},
    415: {"model": Failure, "description": "请使用 application/octet-stream"},
    429: {"model": Failure, "description": "投稿过于频繁或待审数量已满"},
})
def submit(request: Request, raw: bytes = Body(media_type="application/octet-stream")) -> Receipt:
    with auth.transaction(request, write=False) as db:
        user = auth.current(db, request)
        auth.require_feature(user, "submit")
        owner = user.id
    check_throttle(request, PUBLISH, target_id=owner)
    clean, small, (width, height) = sanitize(raw)
    source, digest = sha256(raw).hexdigest(), sha256(clean).hexdigest()
    with Session(request.app.state.engine) as db, db.begin():
        lock_writes(db, api=True)
        user = auth.current(db, request, write=True)
        auth.require_feature(user, "submit")
        if user.id != owner:
            raise auth.AccountError(401, "AUTH_REQUIRED", "请重新登录")
        pending = Submission.status == "pending"
        if (db.scalar(select(ArchiveItem.id).where(matches_image(digest, source)).limit(1)) or
                db.scalar(select(Submission.id).where(pending, Submission.digest == digest).limit(1))):
            raise auth.AccountError(409, "INVALID_ARGUMENT", "这张图片已经收录或正在审核，请勿重复投稿")
        count = select(func.count()).select_from(Submission).where(pending, Submission.user_id == owner)
        if db.execute(count).scalar_one() >= 10:
            raise auth.AccountError(429, "RATE_LIMITED", "已有 10 张图片待审核，请等审核完成后再投稿")
        row = Submission(user_id=owner, status="pending", source_digest=source, digest=digest, payload=clean,
                         thumbnail=small, width=width, height=height, created_at=datetime.now(timezone.utc))
        db.add(row)
        db.flush()
        return receipt(row)


@router.get("/submissions", summary="查看本人的投稿和审核结果")
def history(request: Request, before: int | None = Query(None, gt=0, le=2**63 - 1),
            focus: int | None = Query(None, gt=0, le=2**63 - 1)) -> History:
    with auth.transaction(request, write=False) as db:
        owner = auth.current(db, request)
        stmt = (select(Submission, ArchiveItem.name, ArchiveItem.id).options(undefer(Submission.thumbnail))
                .outerjoin(ArchiveItem, (ArchiveItem.id == Submission.meme_id) & ArchiveItem.visible()
                           & (ArchiveItem.contributor_id == owner.id))
                .where(Submission.user_id == owner.id))
        if before is not None:
            stmt = stmt.where(Submission.id < before)
            if focus is not None:
                stmt = stmt.where(Submission.id != focus)
        elif focus is not None:
            stmt = stmt.order_by((Submission.id == focus).desc())
        rows = db.execute(stmt.order_by(Submission.id.desc()).limit(21)).all()
        data = [receipt(*row) for row in rows[:20]]
        return History(data=data, next_before=data[-1].id if len(rows) > 20 else None)
