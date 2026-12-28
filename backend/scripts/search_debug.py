"""Read-only Local Admin search diagnostics for VS Code Terminal."""
import argparse
import json

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from admin.search_debug import DebugQuery, run
from app.database import check_schema, database, storage_root


def main():
    parser = argparse.ArgumentParser(description="解释奶蛙搜索结果，不修改图库")
    parser.add_argument("q", help="搜索原文")
    parser.add_argument("--hybrid", action="store_true", help="使用已配置的模型或 HTTP 服务")
    parser.add_argument("--tag", action="append", default=[])
    parser.add_argument("--series")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--sort", default="relevance", choices=["relevance", "likes", "newest", "oldest"])
    parser.add_argument("--cursor")
    args = vars(parser.parse_args())
    args["mode"] = "hybrid" if args.pop("hybrid") else "text"
    try:
        query = DebugQuery.model_validate(args)
    except ValidationError as exc:
        parser.error(str(exc))
    engine = database()
    try:
        check_schema(engine)
        print(json.dumps(run(storage_root(), engine, query), ensure_ascii=False, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, SQLAlchemyError) as exc:
        raise SystemExit(f"搜索诊断失败（{type(exc).__name__}），请先检查 bun run db:status") from exc
