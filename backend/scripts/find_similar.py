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
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "backend"))

from sqlalchemy import delete, insert, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, raiseload

from app.database import check_schema, database, storage_root
from app.models import ArchiveItem, SimilarMeme
from app.services.ingest import lock_writes

STORED = 24  # 多留一些候选图，避免下架后不够一页。


def open_model(models: Path, looks: Path):
    os.environ.setdefault("YOLO_OFFLINE", "true")
    sys.path.insert(0, str(models / "scripts"))
    from similar import Similar  # type: ignore[import-not-found]
    return Similar(db=looks, device="cpu")


def look_at(pictures: list[ArchiveItem], root: Path, similar) -> list[int]:
    """缓存新图的特征，返回无法读取的图片编号。"""
    unreadable = []
    for number, picture in enumerate(pictures, 1):
        try:
            similar.add(root / picture.media_key("original"), picture.sha256)
        except (OSError, ValueError):
            unreadable.append(picture.id)
        print(f"\r看了 {number} / {len(pictures)} 张新图片", end="" if number < len(pictures) else "\n", flush=True)
    return unreadable


def compare(digests: set[str], similar) -> dict[str, list[str]]:
    """特征库可能包含待审图片，只在已上架的图片之间比较。"""
    names, files, themes, crops = similar.load()
    rows = [row for row, name in enumerate(names) if name in digests]
    index = [names[row] for row in rows], [files[row] for row in rows], themes[rows], crops[rows]
    return {name: [other["name"] for other in similar.rank(index, file, theme, crop, STORED)]
            for name, file, theme, crop in zip(*index)}


def store(db: Session, alike: dict[str, list[str]]) -> None:
    lock_writes(db)
    # 锁定后重新读取摘要，跳过推理期间已替换的图片。
    query = select(ArchiveItem.sha256, ArchiveItem.id).where(ArchiveItem.visible(), ArchiveItem.extension != "gif")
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
            query = select(ArchiveItem).where(ArchiveItem.visible(), ArchiveItem.extension != "gif")
            online = db.scalars(query.options(raiseload("*"))).all()
        print("正在打开模型", flush=True)
        similar = open_model(models, looks)
        known = set(similar.load()[0])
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


def main() -> int:
    parser = argparse.ArgumentParser(description="找出每张图片最像的图片，给网站的相关奶蛙用。上线一批新图片，或者替换过图片以后运行一次")
    parser.add_argument("--models", type=Path, default=PROJECT.parent / "naiwa-yolo-model",
                        help="naiwa-yolo-model 的文件夹，默认在项目文件夹的旁边")
    parser.add_argument("--looks", type=Path, default=PROJECT / "inbox" / ".similar.db",
                        help="记住每张图片长什么样的文件，默认是 inbox/.similar.db")
    args = parser.parse_args()
    if not (args.models / "model" / "similar.pt").is_file():
        print(f"{args.models} 里没有模型。先运行：\n"
              f'git clone --depth 1 https://github.com/JunWeiLi233/naiwa-yolo-model "{args.models}"', file=sys.stderr)
        return 2
    try:
        return run(args.models, args.looks)
    except KeyboardInterrupt:
        print("\n停下了。看过的都记住了，再运行一次会接着看", file=sys.stderr)
        return 130
    except sqlite3.Error as exc:
        print(f"{args.looks}: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, SQLAlchemyError, ImportError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
