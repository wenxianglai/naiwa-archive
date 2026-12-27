"""Check a local duplicate adapter with fixtures, scan active originals or read the latest report."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from sqlalchemy.exc import SQLAlchemyError

from app.database import PROJECT, check_schema, database, setting, storage_root
from app.services.duplicates import Adapter, Picture, fingerprint, scan

EXAMPLE = PROJECT / "docs/duplicates/example_adapter.py"


def configured_adapter(example: bool) -> Adapter:
    if example:
        return Adapter(Path(sys.executable), EXAMPLE, "example-v1")
    script = setting("NAIWA_DUPLICATE_SCRIPT").strip()
    version = setting("NAIWA_DUPLICATE_VERSION").strip()
    if not script or not version:
        raise ValueError("请配置 NAIWA_DUPLICATE_SCRIPT 和 NAIWA_DUPLICATE_VERSION。"
                         "无模型时可运行 bun run duplicates:check -- --example")
    python = PROJECT / Path(setting("NAIWA_DUPLICATE_PYTHON") or sys.executable).expanduser()
    path = (PROJECT / Path(script).expanduser()).resolve()
    if path == EXAMPLE.resolve() or not path.is_file() or not python.is_file():
        raise ValueError("请检查专用查重脚本和 Python 路径，示例仅供 --example 联调")
    timeout = int(setting("NAIWA_DUPLICATE_TIMEOUT", "1800"))
    if timeout < 1:
        raise ValueError("NAIWA_DUPLICATE_TIMEOUT 必须为正整数秒")
    return Adapter(python, path, version, timeout)


def main() -> int:
    parser = argparse.ArgumentParser(description="专用模型查重，只生成本地复核报告")
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("check", help="仅用三张样图验证调用协议")
    check.add_argument("--example", action="store_true", help="使用示例 adapter，无需模型或数据库")
    run = actions.add_parser("scan", help="检查所有在架图片")
    run.add_argument("--full", action="store_true", help="忽略缓存，要求模型重算")
    for command in (run, actions.add_parser("report", help="仅查看当前报告")):
        command.add_argument("--json", action="store_true")
    args = parser.parse_args()
    adapter = configured_adapter(args.action == "check" and args.example)
    if args.action == "check":
        pictures = []
        for index, filename in enumerate(("1.jpg", "2.png", "3.jpg"), 1):
            path = PROJECT / "docs/mock/images" / filename
            pictures.append(Picture(id=index, path=str(path), sha256=fingerprint(path)))
        with TemporaryDirectory() as folder:
            result = adapter.run(pictures, Path(folder), full=True, sample=True)
        label = "示例协议检查通过，未运行真实模型" if args.example else "模型协议检查通过"
        print(f"{label} · 3 张样图 · {len(result.pairs)} 对候选")
        return 0

    root, engine = storage_root(), database()
    try:
        check_schema(engine)
        url = engine.url
        key = json.dumps([str(root), url.host, url.port, url.database])
        directory = PROJECT / ".naiwa-duplicates" / hashlib.sha256(key.encode()).hexdigest()[:24]
        result, cached = scan(engine, root, directory, adapter, full=getattr(args, "full", False),
                              report_only=args.action == "report")
    finally:
        engine.dispose()
    if args.json:
        print(result.model_dump_json())
    else:
        print(f"{'缓存' if cached else '新报告'} · {result.model_version} · {len(result.processed)} 张在架图片"
              f" · {len(result.pairs)} 对待复核，未修改图库")
        for pair in result.pairs:
            print(f"NW-{pair.a:06d}  NW-{pair.b:06d}  score={pair.score:.4f}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        print(f"查重未完成：{exc}", file=sys.stderr)
        raise SystemExit(2)
