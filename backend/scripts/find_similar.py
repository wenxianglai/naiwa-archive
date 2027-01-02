# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = [
#     "ultralytics==8.4.253", "torch==2.14.1", "torchvision==0.29.1",
#     "sqlalchemy==2.0.59", "psycopg[binary]==3.3.11", "python-dotenv==1.2.4", "pydantic==2.14.4",
# ]
# ///
"""用 similar.pt 离线计算画面相似度。收录新图或换图后，在项目根目录运行 uv run backend/scripts/find_similar.py。"""
import argparse
import os
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "backend"))

from sqlalchemy import delete, insert, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, raiseload

from app.database import begin_api_request, check_schema, database, storage_root
from app.models import ArchiveItem, SimilarMeme
from app.services.ingest import lock_writes
from scripts.ask_model import static_for_model

STORED = 24  # 多留一些候选图，避免下架后不够一页。
EXPLORE_BATCH = 40
FIRST_SCREEN = (6, 16)


def require_model(models: Path) -> None:
    if not (models / "model" / "similar.pt").is_file():
        raise ValueError(f"{models} 里没有模型。先运行：\n"
                         f'git clone --depth 1 https://github.com/JunWeiLi233/naiwa-yolo-model "{models}"')


def open_model(models: Path, looks: Path):
    os.environ.setdefault("YOLO_OFFLINE", "true")
    sys.path.insert(0, str(models / "scripts"))
    from similar import Similar  # type: ignore[import-not-found]
    return Similar(db=looks, device="cpu")


def look_at(pictures: Sequence[ArchiveItem], root: Path, similar) -> list[int]:
    """缓存新图的特征，返回无法读取的图片编号。"""
    unreadable = []
    for number, picture in enumerate(pictures, 1):
        if picture.extension == "gif":
            continue
        path = root / picture.media_key("original")
        try:
            with path.open("rb") as stream:
                if not static_for_model(stream):
                    raise ValueError("静态原图格式与图库记录不符")
            similar.add(path, picture.sha256)
        except (OSError, ValueError):
            unreadable.append(picture.id)
        print(f"\r看了 {number} / {len(pictures)} 张新图片", end="" if number < len(pictures) else "\n", flush=True)
    return unreadable


def compare(digests: set[str], similar) -> dict[str, list[str]]:
    """特征库可能包含待审图片，只在已上架的图片之间比较。"""
    names, files, themes, crops = similar.load()
    rows = [row for row, name in enumerate(names) if name in digests and name == files[row]]
    index = [names[row] for row in rows], [files[row] for row in rows], themes[rows], crops[rows]
    return {name: [other["name"] for other in similar.rank(index, file, theme, crop, STORED)]
            for name, file, theme, crop in zip(*index)}


def store(db: Session, alike: dict[str, list[str]]) -> None:
    lock_writes(db)
    # 锁定后重新读取摘要，跳过推理期间已替换的图片。
    query = select(ArchiveItem.sha256, ArchiveItem.id).where(ArchiveItem.visible("static"))
    ids = {digest: key for digest, key in db.execute(query)}
    rows = [{"meme_id": ids[digest], "similar_id": ids[other], "position": position}
            for digest, similar in alike.items() if digest in ids
            for position, other in enumerate(similar) if other in ids]
    db.execute(delete(SimilarMeme))
    if rows:
        db.execute(insert(SimilarMeme), rows)


def run(models: Path, looks: Path) -> int:
    engine, root = database(), storage_root()
    try:
        check_schema(engine)
        with Session(engine) as db:
            query = select(ArchiveItem).where(ArchiveItem.visible("static"))
            online = db.scalars(query.options(raiseload("*"))).all()
        if not online:
            with Session(engine) as db, db.begin():
                store(db, {})
            print("没有在架静态图，已清空相似关系")
            return 0
        require_model(models)
        print("正在打开模型", flush=True)
        similar = open_model(models, looks)
        known = {name for name, digest in zip(*similar.load()[:2]) if name == digest}
        unreadable = look_at([picture for picture in online if picture.sha256 not in known], root, similar)
        alike = compare({picture.sha256 for picture in online}, similar)
        if online and not alike:
            raise ValueError(f"{root} 里的原图一张也打不开。请检查 NAIWA_STORAGE")
        with Session(engine) as db, db.begin():
            store(db, alike)
    finally:
        engine.dispose()
    print(f"比较了 {len(alike)} 张图片。网站的相关奶蛙现在先放看上去最像的")
    if unreadable:
        print(f"这些图片的原图打不开，还是按标签和系列推荐：{unreadable}", file=sys.stderr)
    return 1 if unreadable else 0


def rebuild_explore(models: Path, *, if_missing: bool = False) -> int:
    """用原图独立重建探索页特征，保留审核缓存和相关图片排行。"""
    from app.services.explore_neighbors import explore_paths

    cache, recovery = explore_paths()
    if recovery.resolve() == cache.resolve():
        raise ValueError("探索页恢复文件不能与审核缓存共用路径")
    recovery.parent.mkdir(parents=True, exist_ok=True)
    # 多个 API 进程同时启动时只做一轮推理。进程退出后 SQLite 自动释放写锁。
    with closing(sqlite3.connect(recovery.with_suffix(".lock.db"), timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if if_missing and getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY:
                return 0
            raise
        if if_missing and (cache.exists() or recovery.exists()):
            return 0
        progress = recovery.with_suffix(".building.db") if if_missing else None
        if progress and progress.resolve() == cache.resolve():
            raise ValueError("探索页进度文件不能与审核缓存共用路径")
        try:
            if progress:
                progress.unlink(missing_ok=True)
            return _extract_explore(models, cache, recovery, progress)
        finally:
            if progress:
                progress.unlink(missing_ok=True)


def _extract_explore(models: Path, cache: Path, recovery: Path, progress: Path | None) -> int:
    from app.services.explore_neighbors import _features, _save_snapshot

    root = storage_root()
    engine = database()
    try:
        check_schema(engine)
        with Session(engine) as db:
            begin_api_request(db, write=False)
            online = db.scalars(select(ArchiveItem).where(ArchiveItem.visible("static")).options(raiseload("*"))
                                .order_by(ArchiveItem.id.desc())).all()
            visible = {p.sha256: (p.id, root / p.media_key("original")) for p in online}
    finally:
        engine.dispose()
    if not online:
        print("没有在架静态图，保留原恢复文件")
        return 0
    require_model(models)
    with TemporaryDirectory(dir=recovery.parent) as temp:
        path = Path(temp) / "features.db"
        model = open_model(models, path)
        if progress:
            import torch  # type: ignore[import-not-found]

            torch.set_num_threads(1)
        # 首屏先提供手机和宽屏所需的图片，完整分页仍然以 40 张为界。
        stops = [n for n in FIRST_SCREEN if n < min(EXPLORE_BATCH, len(online))] if progress else []
        if progress:
            stops.extend(range(EXPLORE_BATCH, len(online), EXPLORE_BATCH))
        start = 0
        for count in [*stops, len(online)]:
            page = online[start:count]
            start = count
            if look_at(page, root, model):
                raise ValueError("部分原图无法读取，保留原恢复文件")
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                if db.execute("SELECT 1 FROM pictures WHERE id IS NOT name LIMIT 1").fetchone() is not None:
                    raise ValueError("原图内容与图库摘要不符，保留原恢复文件")
            groups, retry = _features(path, visible)
            if retry or not any(len(group) == count for group in groups.values()):
                raise ValueError("特征不完整，保留原恢复文件")
            # 验证完整前缀后才公布进度，不能把上一页和新一页的跨页关系漏掉。
            if progress and count < len(online):
                try:
                    _save_snapshot(progress, visible, groups)
                except PermissionError:
                    # Windows 上读请求可能短暂占用旧快照，下一批再更新。
                    pass
        if progress:
            if cache.exists():
                return 0
            try:
                os.link(path, recovery)
            except FileExistsError:
                return 0
        else:
            path.replace(recovery)
    print(f"已重建 {len(online)} 张在架图片的探索页特征")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="找出每张图片最像的图片，给网站的相关奶蛙用。上线一批新图片，或者替换过图片以后运行一次")
    parser.add_argument("--models", type=Path, default=PROJECT.parent / "naiwa-yolo-model",
                        help="naiwa-yolo-model 的文件夹，默认在项目文件夹的旁边")
    parser.add_argument("--looks", type=Path, default=PROJECT / "inbox" / ".similar.db",
                        help="记住每张图片长什么样的文件，默认是 inbox/.similar.db")
    parser.add_argument("--explore-only", action="store_true", help="只从在架原图重建探索页恢复文件，不写图库和审核缓存")
    parser.add_argument("--if-missing", action="store_true", help="仅在两份特征文件都缺失时重建探索页")
    args = parser.parse_args()
    if args.if_missing and not args.explore_only:
        parser.error("--if-missing 必须与 --explore-only 一起使用")
    try:
        if args.explore_only:
            return rebuild_explore(args.models, if_missing=args.if_missing)
        return run(args.models, args.looks)
    except KeyboardInterrupt:
        message = "取消重建，保留原恢复文件" if args.explore_only else "停下了。看过的都记住了，再运行一次会接着看"
        print(f"\n{message}", file=sys.stderr)
        return 130
    except sqlite3.Error as exc:
        print(f"数据库错误：{exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, SQLAlchemyError, ImportError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
