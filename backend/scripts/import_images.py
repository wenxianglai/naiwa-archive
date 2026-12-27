"""Batch import from one directory. Run python -m scripts.import_images --help."""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from PIL import Image
from pydantic import TypeAdapter
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.database import check_schema, database, storage_root
from app.services.ingest import Metadata, Result, ingest


def natural_key(path: Path):
    parts = re.split(r"([0-9]+)", path.name.casefold())
    return ([int(s) if i % 2 else s for i, s in enumerate(parts)], path.name)


def run(source: Path, root: Path, defaults: Metadata, manifest: Path | None, dry_run: bool,
        *, engine: Engine | None = None) -> int:
    if not source.is_dir():
        raise ValueError("请指定有效的输入目录")
    if source == root or root in source.parents:
        raise ValueError("请将输入目录与 storage 分开")
    files = sorted((p for p in source.iterdir() if not p.name.startswith(".") and not p.is_symlink()
                    and p.is_file() and p != manifest), key=natural_key)
    overrides = {}
    if manifest:
        overrides = TypeAdapter(dict[str, Metadata]).validate_json(manifest.read_bytes())
        unknown = set(overrides) - {p.name for p in files}
        if unknown:
            raise ValueError(f"manifest 中的文件不存在或已跳过: {sorted(unknown)}")
    own_engine = engine is None
    engine = engine or database()
    stats: Counter[str] = Counter()
    seen = set()
    try:
        check_schema(engine)
        for path in files:
            try:
                raw = path.read_bytes()
                digest = hashlib.sha256(raw).digest() if dry_run else None
                if dry_run and digest in seen:
                    result = Result(status="duplicate", message="本批次重复")
                else:
                    meta = overrides.get(path.name, Metadata())
                    fields = {**defaults.model_dump(), **meta.model_dump(exclude_unset=True)}
                    result = ingest(raw, Metadata(**fields), root, engine, dry_run=dry_run)
                    if dry_run and result.status == "ready":
                        seen.add(digest)
            except (OSError, SyntaxError, ValueError, Image.DecompressionBombError,
                    Image.DecompressionBombWarning) as exc:
                message = "无法识别为静态 JPEG 或 PNG" if isinstance(exc, Image.UnidentifiedImageError) else str(exc)
                result = Result(status="error", message=message)
            stats[result.status] += 1
            print(json.dumps({"file": path.name, **result.model_dump(exclude_none=True)}, ensure_ascii=False))
    finally:
        if own_engine:
            engine.dispose()
    print(json.dumps({"summary": dict(stats), "total": len(files)}))
    return 1 if stats["error"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="将本地静态 JPEG / PNG 按文件名自然排序入库")
    parser.add_argument("source", type=Path, help="输入目录，只处理当前层")
    parser.add_argument("--tag", action="append", default=[], help="默认标签，可重复")
    parser.add_argument("--series", help="默认系列")
    parser.add_argument("--manifest", type=Path, help="按文件名设置 name、tag 或 series 的 JSON")
    parser.add_argument("--dry-run", action="store_true", help="验证并预览结果，不写入图库")
    args = parser.parse_args()
    try:
        return run(args.source.resolve(), storage_root(), Metadata(tag=args.tag, series=args.series),
                   args.manifest.resolve() if args.manifest else None, args.dry_run)
    except KeyboardInterrupt:
        print("导入已中断。请重新执行同一命令，已提交的图片将自动跳过。", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
