"""Versioned local snapshots. No database or network access in this module."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field
from app.schemas.archive import Label


DRAFTS = "drafts/drafts.json"
DUMP = "database/archive.dump"
FORMAT = "naiwa.backup"
MIB = 1024 * 1024


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    name: Label | None = None
    series: Label | None
    tag: list[Label]
    editedAt: int = Field(default=0, ge=0, le=2**53 - 1)


def read_drafts(path: Path) -> tuple[str, dict[str, Draft]]:
    if path.stat().st_size > 16 * MIB:
        raise ValueError("草稿文件超过 16 MiB")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if (not isinstance(data, dict) or set(data) != {"format", "version", "exportedAt", "records"}
                or data["format"] != "naiwa.drafts" or type(data["version"]) is not int or data["version"] != 1
                or not isinstance(data["records"], list) or len(data["records"]) > 50000
                or not isinstance(data["exportedAt"], str)):
            raise ValueError
        datetime.fromisoformat(data["exportedAt"])
        records: dict[str, Draft] = {}
        for row in data["records"]:
            item = Draft.model_validate(row)
            if any("\0" in text or len(text) > 40 for text in [row.get("name") or "", row["series"] or "", *row["tag"]]):
                raise ValueError
            if item.digest in records or len(set(item.tag)) != len(item.tag):
                raise ValueError
            records[item.digest] = item
    except (ValueError, RecursionError) as exc:
        raise ValueError("草稿格式无效或有重复记录，请从审核页重新导出 JSON") from exc
    return data["exportedAt"], records


def draft_info(path: Path) -> dict:
    exported_at, records = read_drafts(path)
    return {"exportedAt": exported_at, "records": len(records)}


def checked_stat(path: Path) -> os.stat_result:
    info = path.lstat()
    if (getattr(info, "st_reparse_tag", 0) or
            not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
        raise ValueError(f"不支持符号链接、目录联接或特殊文件：{path}")
    return info


def check_root(path: Path, *, directory: bool = True) -> None:
    # Check every existing component before creating a destination or reading a source.
    for ancestor in reversed(path.absolute().parents):
        if os.path.lexists(ancestor) and not stat.S_ISDIR(checked_stat(ancestor).st_mode):
            raise ValueError(f"路径不是目录：{ancestor}")
    if stat.S_ISDIR(checked_stat(path).st_mode) != directory:
        raise ValueError(f"文件或目录类型不正确：{path}")


@dataclass(frozen=True)
class Source:
    path: Path
    size: int
    identity: tuple[int, int, int, int]

    @classmethod
    def read(cls, path: Path) -> "Source":
        info = checked_stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"需要普通文件：{path}")
        return cls(path, info.st_size, (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns))


@dataclass
class Plan:
    files: dict[str, Source] = field(default_factory=dict)
    directories: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    drafts: dict | None = None

    def size(self, section: str) -> int:
        return sum(source.size for key, source in self.files.items() if key.startswith(section + "/"))


def excluded(key: str) -> bool:
    name = key.rsplit("/", 1)[-1].lower()
    if (name in (".env", ".ds_store", ".git", ".gitignore", ".gitkeep", ".review.lock", "thumbs.db")
            or name.startswith(".env.") or name.endswith((".pt", ".pth", ".onnx", ".safetensors", ".pem", ".key"))):
        return True
    if key.startswith("media/.restore/"):
        return key != "media/.restore/scenes.json"
    return key in {"inbox/.similar.db", "inbox/.similar.db-wal", "inbox/.similar.db-shm",
                   "inbox/.similar.db-journal", "media/crawl"}


def scan(roots: dict[str, Path], drafts: Path | None) -> Plan:
    plan = Plan()

    def collect(directory: Path, prefix: str):
        plan.directories.append(prefix)
        for path in sorted(directory.iterdir()):
            key = f"{prefix}/{path.name}"
            if "\\" in path.name:
                raise ValueError(f"文件名包含不可移植的反斜线：{path}")
            info = checked_stat(path)
            if excluded(key):
                plan.excluded.append(key)
            elif stat.S_ISDIR(info.st_mode):
                collect(path, key)
            else:
                plan.files[key] = Source.read(path)

    paths = [root.resolve() for root in roots.values()]
    if len(paths) > 1 and (paths[0].is_relative_to(paths[1]) or paths[1].is_relative_to(paths[0])):
        raise ValueError("媒体和 Inbox 不能使用相同或嵌套的目录")
    for section, root in roots.items():
        check_root(root)
        collect(root, section)
    if drafts:
        check_root(drafts, directory=False)
        plan.files[DRAFTS] = Source.read(drafts)
        plan.drafts = draft_info(drafts)
    return plan


def destination(output: Path, sources: list[Path]) -> Path:
    """Return an existing directory on the target volume without creating anything."""
    if not output.is_absolute():
        raise ValueError("备份目标需要绝对路径")
    nearest = output
    while not os.path.lexists(nearest):
        if nearest == nearest.parent:
            raise ValueError(f"备份目标磁盘不可用，请确认已挂载：{nearest}")
        nearest = nearest.parent
    check_root(nearest)
    for source in sources:
        if output.resolve().is_relative_to(source.resolve()) or source.resolve().is_relative_to(output.resolve()):
            raise ValueError(f"备份目录和源目录不能互相包含：{source}")
    return nearest


def show_preview(plan: Plan, output: Path, available: int, db_size: int | None) -> None:
    def mib(size: int) -> str:
        return f"{size / MIB:,.2f} MiB"

    estimate = sum(f.size for f in plan.files.values()) + (db_size or 0)
    reserve = max(32 * MIB, estimate // 20)
    print(f"备份位置：{output}")
    for section in ("inbox", "media"):
        if section in plan.directories:
            count = sum(key.startswith(section + "/") for key in plan.files)
            print(f"{section}：{count} 个文件，{mib(plan.size(section))}")
    if db_size is not None:
        print(f"PostgreSQL：{mib(db_size)}（按数据库占用估算，实际 dump 大小会有差异）")
    if plan.drafts is None:
        print("未包含浏览器草稿。需先从审核页导出，再用 --drafts 指定 JSON 文件。")
    else:
        print(f"包含草稿：{plan.drafts['records']} 条，导出时间 {plan.drafts['exportedAt']}")
    if "media/crawl" in plan.excluded:
        print("未备份 crawl/，如有需要保留的采集资料或训练结果，请另存该目录。")
    if plan.excluded:
        print(f"排除 {len(plan.excluded)} 项（含目录）：" + "、".join(plan.excluded[:8]))
    print(f"预计 {mib(estimate)}，另留 {mib(reserve)}，目标磁盘可用 {mib(available)}", flush=True)
    if available < estimate + reserve:
        raise ValueError("磁盘空间不足，请用 --output 指定其他磁盘")


def checksum(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def copy_source(source: Source, target: Path) -> str:
    if Source.read(source.path) != source:
        raise ValueError(f"备份期间源文件发生变化：{source.path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with source.path.open("rb") as src, target.open("xb") as dst:
        while block := src.read(MIB):
            digest.update(block)
            dst.write(block)
    if target.stat().st_size != source.size:
        raise ValueError(f"源文件大小发生变化：{source.path}")
    shutil.copystat(source.path, target)
    return digest.hexdigest()


def write_json(path: Path, value: dict):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def create(roots: dict[str, Path], drafts: Path | None, output: Path, *, preview: bool,
           revision: str | None = None, db_size: int | None = None, dump: Callable[[Path], None] | None = None,
           verify: Callable[[Path], object],
           baseline: Callable[[dict[str, str]], dict] | None = None) -> Path | None:
    target = destination(output, list(roots.values()))
    plan = scan(roots, drafts)
    show_preview(plan, output, shutil.disk_usage(target).free, db_size)
    if preview:
        return None
    kind = "full" if dump else "inbox"
    started = datetime.now(timezone.utc)
    name = kind + "-" + started.astimezone().strftime("%Y%m%d-%H%M%S-%f")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    final = output / name
    temp = Path(tempfile.mkdtemp(dir=output, prefix=f".incomplete-{name}-"))
    print(f"写入临时目录：{temp}", flush=True)
    sums = {}
    for folder in plan.directories:
        (temp / folder).mkdir()
    if dump:
        (temp / DUMP).parent.mkdir()
        dump(temp / DUMP)
        sums[DUMP] = checksum(temp / DUMP)
    for key, source in plan.files.items():
        sums[key] = copy_source(source, temp / key)
    manifest = {"format": FORMAT, "version": 1, "kind": kind, "createdAt": started.isoformat(),
                "revision": revision, "drafts": plan.drafts, "excluded": plan.excluded,
                "directories": plan.directories, "files": len(sums),
                "bytes": sum((temp / key).stat().st_size for key in sums)}
    if baseline:
        manifest["verification"] = baseline(sums)
    write_json(temp / "manifest.json", manifest)
    sums["manifest.json"] = checksum(temp / "manifest.json")
    write_json(temp / "checksums.json", sums)
    verify(temp)
    if scan(roots, drafts) != plan:
        raise ValueError("备份期间源文件发生变化，请暂停写入后重试")
    if os.path.lexists(final):
        raise FileExistsError(f"备份目录已存在：{final}")
    temp.rename(final)
    print(f"备份完成：{final}")
    return final


def inventory(folder: Path) -> tuple[dict[str, str], Path | None]:
    """Walk only the actual tree. Never use manifest paths as file addresses."""
    check_root(folder)
    actual: dict[str, str] = {}
    directories: set[str] = set()

    def walk(directory: Path):
        for path in directory.iterdir():
            key = path.relative_to(folder).as_posix()
            if stat.S_ISDIR(checked_stat(path).st_mode):
                directories.add(key)
                walk(path)
            elif key != "checksums.json":
                actual[key] = checksum(path)

    walk(folder)
    if "manifest.json" not in actual:
        raise ValueError("缺失 manifest.json")
    info = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if (not isinstance(info, dict) or info.get("format") != FORMAT or info.get("version") != 1
            or info.get("kind") not in ("inbox", "full")):
        raise ValueError("无法识别的备份格式或版本")
    full = info["kind"] == "full"
    revision = info.get("revision")
    if (full and not isinstance(revision, str)) or (not full and revision is not None):
        raise ValueError("数据库版本格式错误")
    if "verification" in info and not isinstance(info["verification"], dict):
        raise ValueError("核对信息格式错误")
    required = {"inbox"}
    if full:
        required.update(("database", "media"))
    if info.get("drafts") is not None:
        required.add("drafts")
    if (not isinstance(info.get("directories"), list)
            or not all(isinstance(key, str) for key in info["directories"])
            or directories != set(info["directories"]) | required or not required.issubset(directories)):
        raise ValueError("备份目录缺失或多出")
    if full != (DUMP in actual) or (full and not info.get("revision")):
        raise ValueError("数据库备份或版本信息不符合清单")
    if (info.get("drafts") is not None) != (DRAFTS in actual):
        raise ValueError("草稿文件与清单不符")
    if DRAFTS in actual and draft_info(folder / DRAFTS) != info["drafts"]:
        raise ValueError("草稿数量或导出时间有变化")
    return actual, folder / DUMP if full else None


def check_totals(folder: Path, actual: dict[str, str]) -> None:
    info = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    files = set(actual) - {"manifest.json"}
    if (type(info["version"]) is not int or type(info.get("files")) is not int or info["files"] != len(files)
            or type(info.get("bytes")) is not int
            or info["bytes"] != sum((folder / key).stat().st_size for key in files)):
        raise ValueError("备份文件校验不一致，文件数或总字节数不符")
