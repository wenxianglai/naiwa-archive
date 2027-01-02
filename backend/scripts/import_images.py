"""将一个目录中的图片送到管理端待审核队列。"""
import argparse
import hashlib
import json
import sys
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

from PIL import Image
from pydantic import TypeAdapter
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from admin.inbox import _library, _scan, save_pending
from admin.uploads import check_format
from app.database import PROJECT, check_schema, database, storage_root
from app.services.gif import read_media
from app.services.ingest import Metadata, decode_archive
from scripts.inbox_files import natural_key, review_lock


def run(source: Path, root: Path, defaults: Metadata, manifest: Path | None, dry_run: bool,
        *, engine: Engine | None = None, inbox: Path | None = None) -> int:
    if not source.is_dir():
        raise ValueError("请指定有效的输入目录")
    if source.resolve() == root.resolve() or root.resolve() in source.resolve().parents:
        raise ValueError("请将输入目录与 storage 分开")
    files = sorted((p for p in source.iterdir() if not p.name.startswith(".") and not p.is_symlink()
                    and p.is_file() and p != manifest), key=natural_key)
    overrides = {}
    if manifest:
        overrides = TypeAdapter(dict[str, Metadata]).validate_json(manifest.read_bytes())
        unknown = set(overrides) - {p.name for p in files}
        if unknown:
            raise ValueError(f"manifest 中的文件不存在或已跳过: {sorted(unknown)}")
    if inbox is None:
        inbox = root.parent / "inbox"
    if inbox.resolve() == root.resolve() or root.resolve() in inbox.resolve().parents:
        raise ValueError("待审目录不能放在媒体目录内")
    own_engine = engine is None
    engine = engine or database()
    stats: Counter[str] = Counter()
    try:
        check_schema(engine)
        if not dry_run:
            inbox.mkdir(parents=True, exist_ok=True)
        with (nullcontext() if dry_run else review_lock(inbox)):
            with Session(engine) as db:
                seen = set(_library(db, root))
            seen.update(key for key, entry in _scan(inbox).items() if not entry.can_reupload)
            for path in files:
                result = {"file": path.name}
                try:
                    with path.open("rb") as stream:
                        raw = read_media(stream, gif=path.suffix.lower() == ".gif")
                    check_format(raw, path.name)
                    digest = hashlib.sha256(raw).hexdigest()
                    result["digest"] = digest
                    if digest in seen:
                        result["status"] = "duplicate"
                    else:
                        decoded = decode_archive(raw)
                        decoded.image.close()
                        meta = overrides.get(path.name, Metadata())
                        fields = {**defaults.model_dump(exclude_unset=True), **meta.model_dump(exclude_unset=True)}
                        if not dry_run:
                            save_pending(inbox, path.name, raw, digest, decoded.extension, Metadata(**fields))
                        result["status"] = "ready" if dry_run else "queued"
                        seen.add(digest)
                except (OSError, SyntaxError, ValueError, Image.DecompressionBombError,
                        Image.DecompressionBombWarning) as exc:
                    result["status"] = "error"
                    result["message"] = ("无法识别为静态 JPEG、PNG 或 GIF"
                                         if isinstance(exc, Image.UnidentifiedImageError) else str(exc))
                stats[result["status"]] += 1
                print(json.dumps(result, ensure_ascii=False))
    finally:
        if own_engine:
            engine.dispose()
    print(json.dumps({"summary": dict(stats), "total": len(files)}))
    return 1 if stats["error"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="将本地静态 JPEG / PNG 或 GIF 按文件名自然排序送审，不发布图片")
    parser.add_argument("source", type=Path, help="输入目录，只处理当前层")
    parser.add_argument("--tag", action="append", default=[], help="默认标签，可重复")
    parser.add_argument("--series", help="默认系列")
    parser.add_argument("--manifest", type=Path, help="按文件名设置 name、tag 或 series 的 JSON")
    parser.add_argument("--dry-run", action="store_true", help="验证并预览结果，不写入图库")
    args = parser.parse_args()
    try:
        defaults = {"tag": args.tag, "series": args.series}
        metadata = Metadata(**{key: value for key, value in defaults.items() if value})
        return run(args.source.resolve(), storage_root(), metadata,
                   args.manifest.resolve() if args.manifest else None, args.dry_run, inbox=PROJECT / "inbox")
    except KeyboardInterrupt:
        print("导入已中断。请重新执行同一命令，已送审的图片将自动跳过。", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
