# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = [
#     "ultralytics==8.4.253", "torch==2.14.1", "torchvision==0.29.1", "onnxruntime==1.24.4",
#     "sqlalchemy==2.0.59", "psycopg[binary]==3.3.11", "python-dotenv==1.2.4", "pydantic==2.14.4", "fastapi==0.168.4",
# ]
# ///
"""预计算待收录原图或补齐在架和可恢复图片的双模型探索特征。只读图库。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "backend"))

from sqlalchemy import select
from sqlalchemy.orm import Session, raiseload

from app.database import begin_api_request, check_schema, database, setting, storage_root
from app.models import ArchiveItem
from app.services.explore_features import bind_version, feature_directory, read_features, save_features
from app.services.explore_rebuild import model_directory
from scripts.ask_model import static_for_model


def gallery(*, visible_only: bool = False) -> list[tuple[str, Path]]:
    root = storage_root()
    engine = database()
    try:
        check_schema(engine)
        with Session(engine) as db:
            begin_api_request(db, write=False)
            visible = ArchiveItem.visible()
            items = db.scalars(select(ArchiveItem).options(raiseload("*"))
                               .where(ArchiveItem.extension != "gif",
                                      visible if visible_only else ArchiveItem.review_pending.is_(False))
                               .order_by(visible.desc(), ArchiveItem.id.desc()))
            pictures = {item.sha256: root / item.media_key("original") for item in items}
            if not visible_only:
                # 合并后又换图时，撤销所需的原图可能只留在合并记录中。
                from admin.merge_state import reserved_files

                for item in reserved_files(db):
                    if item.extension != "gif":
                        pictures.setdefault(item.sha256, root / item.media_key("original"))
            return list(pictures.items())
    finally:
        engine.dispose()


def static_digest(path: Path) -> str | None:
    if path.suffix.lower() == ".gif":
        return None
    with path.open("rb") as stream:
        if not static_for_model(stream):
            return None
        stream.seek(0)
        return file_digest(stream, "sha256").hexdigest()


def extract(directory: Path, pictures: list[tuple[str, Path]]) -> int:
    if not pictures:
        return 0
    os.environ["YOLO_OFFLINE"] = "true"
    models = model_directory()
    light = PROJECT / setting("NAIWA_EXPLORE_LIGHT_MODELS", ".naiwa-light")
    sys.path.insert(0, str(models / "scripts"))
    import similar  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]

    sys.path.insert(0, str(light / "scripts"))
    import student_detect  # type: ignore[import-not-found]

    folder = light / "model/student"
    config = (folder / "detect.json").read_bytes()
    weights = folder / "detect.onnx"
    original = similar.Similar(db=directory / "unused.db", device="cpu")
    light_version = sha256(sha256(weights.read_bytes()).digest() + config).hexdigest()
    version = sha256(f"dual-v1:{original.version}:{light_version}".encode()).digest()
    bind_version(directory, version)
    detector = student_detect.Checker({**json.loads(config), "file": str(weights)})
    torch.set_num_threads(1)
    count = 0
    with torch.no_grad(), ThreadPoolExecutor(max_workers=1) as pool:
        for digest, path in pictures:
            if read_features(directory, version, digest) is not None:
                continue
            if static_digest(path) != digest:
                raise ValueError("原图与图库摘要不符")
            pending = pool.submit(detector.check, path)
            first, second = original.checker.check(path), pending.result()
            if first["score"] is None or second["score"] is None:
                raise ValueError("两个检测器都必须成功")
            image = similar.open_picture(path, first["frame"])
            other = image if first["frame"] == second["frame"] else similar.open_picture(path, second["frame"])
            views = torch.stack([similar.views(image, first["boxes"]), similar.views(other, second["boxes"])])
            themes, _ = original.net(views.float())
            save_features(directory, version, digest, themes.cpu().numpy())
            count += 1
            if count % 100 == 0:
                print(f"已补齐 {count} 张", flush=True)
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--image", type=Path, help="只处理这一张待收录原图")
    scope.add_argument("--visible-only", action="store_true", help="API 自动补齐时只处理在架图片")
    args = parser.parse_args()
    directory = feature_directory()
    if directory is None:
        parser.error("请指定 NAIWA_EXPLORE_DUAL_DIR")
    if args.image:
        digest = static_digest(args.image)
        pictures = [(digest, args.image)] if digest else []
    else:
        pictures = gallery(visible_only=args.visible_only)
    count = extract(directory, pictures)
    print(f"共 {len(pictures)} 张，新提取 {count} 张")


if __name__ == "__main__":
    main()
