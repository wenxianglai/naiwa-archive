"""从已上架图片生成搜索模型输入。只读图库，模型环境无需数据库依赖。"""
from hashlib import file_digest, sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import PROJECT, begin_request, database, storage_root
from app.models import ArchiveItem
from app.services.search_models import SearchModels, configured_models


# 沿用示例图库和模型词表里的常用说法，只扩展明确匹配的合集。
SERIES_TERMS = {
    "躺平时刻": ("躺平", "好累", "tired"),
    "生气不服": ("生气", "愤怒", "气死了"),
    "捧腹大笑": ("捧腹", "大笑", "笑死"),
    "伤心时刻": ("伤心", "难过"),
    "干饭时刻": ("干饭", "吃饭"),
    "雨夜都市": ("雨夜", "下雨"),
}


def picture(item: ArchiveItem, extra: dict) -> dict:
    tags = item.tag or extra.get("tag", [])
    series = item.series or extra.get("series")
    aliases = SERIES_TERMS.get(series or "", ())
    terms = [item.name, *tags, series, *extra.get("shows", []), *aliases]
    if item.name:
        terms.append(item.name.removesuffix("奶蛙"))
    shows = list(dict.fromkeys(term for term in terms if term))
    return dict(zh=extra.get("zh") or item.name, en=extra.get("en"), tag=tags, series=series,
                also=list(dict.fromkeys([*extra.get("also", []), *aliases])), shows=shows or None, sha256=item.sha256)


def read_archive(engine: Engine, root: Path, extra: dict) -> tuple[dict, dict[Path, str]]:
    with Session(engine) as db:
        begin_request(db, write=False)
        if engine.dialect.name == "postgresql":
            db.connection().exec_driver_sql("SET TRANSACTION READ ONLY")
        items = db.scalars(select(ArchiveItem).where(
            ArchiveItem.deleted_at.is_(None)).order_by(ArchiveItem.id)).all()

    pictures = {}
    originals = {}
    for item in items:
        row = picture(item, extra.get(item.sha256, {}))
        if not any(row[k] for k in ("zh", "en", "tag", "series", "also")):
            if not row["shows"]:
                continue
            row["zh"] = "、".join(row["shows"])
        path = root / item.media_key("original")
        if path.resolve().parent != root / "original":
            raise ValueError(f"图片 {item.id} 原图路径异常")
        pictures[path.name] = row
        originals[path] = item.sha256
    print(f"真实图库 {len(items)} 张，其中 {len(pictures)} 张有搜索描述")
    return pictures, originals


def fingerprint(models: SearchModels, pictures: dict, originals: dict[Path, str]) -> str:
    # 日常启动不重读所有原图。重新生成时再逐张核对内容。
    files = [*models.inputs(), Path(__file__), Path(__file__).with_name("search_index.py")]
    stats = [(s.st_size, s.st_mtime_ns) for s in (file.stat() for file in [*files, *originals])]
    return sha256(json.dumps([pictures, stats], sort_keys=True).encode()).hexdigest()


def build_archive(directory: Path | None, compile_cpu: bool, if_changed: bool, *, light: bool = False) -> None:
    models, python = configured_models(PROJECT, directory, light=light)
    compile_cpu = compile_cpu and not models.light
    index = models.index(demo=False)
    review = index.parent
    metadata = index.with_suffix(".json")
    previous = json.loads(metadata.read_text("utf8")) if if_changed and metadata.exists() else {}
    if if_changed and (index.exists() or metadata.exists()) and "archive" not in previous:
        print("保留手动导出的搜索索引")
        return
    source = review / "search_pictures.json"
    extra = json.loads(source.read_text("utf8")) if source.is_file() else {}
    engine = database()
    try:
        pictures, originals = read_archive(engine, storage_root(), extra)
    finally:
        engine.dispose()
    if not pictures:
        raise SystemExit("没有可索引的图片，请先添加名称、标签、系列或补充描述。")
    stamp = fingerprint(models, pictures, originals)
    if previous.get("archive") == stamp and index.is_file() and (
            not compile_cpu or index.with_suffix(".cpu").is_file()):
        return
    for path, digest in originals.items():
        with path.open("rb") as original:
            if file_digest(original, "sha256").hexdigest() != digest:
                raise ValueError(f"原图摘要与数据库不一致：{path.name}")

    review.mkdir(exist_ok=True)
    # 计算和编译成功后才替换旧索引，最后更新带有输入摘要的联想词表。
    with TemporaryDirectory(dir=review) as folder:
        target = Path(folder) / index.name
        # uv 在 Windows 上给后端设置 PYTHONHOME。模型可由另一版本 Python 运行。
        command = [python, "-E", "-X", "utf8", str(Path(__file__).with_name("search_index.py")),
                   "--models", str(models.root), "--archive-input", str(target)]
        if models.light:
            command.append("--light")
        if compile_cpu:
            command.append("--compile")
        subprocess.run(command, input=json.dumps(dict(archive=stamp, pictures=pictures)),
                       encoding="utf8", check=True)
        target.replace(index)
        if compile_cpu:
            target.with_suffix(".cpu").replace(index.with_suffix(".cpu"))
        target.with_suffix(".json").replace(metadata)
