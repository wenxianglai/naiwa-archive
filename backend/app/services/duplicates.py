"""Local, versioned file-to-pairs adapter. Never changes the archive or recommendation ranking."""
from concurrent.futures import CancelledError
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
from threading import Event
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, raiseload

from app.database import PROJECT, setting
from app.models import ArchiveItem
from app.services.ingest import lock_writes

PROTOCOL = "naiwa.duplicates.v1"


class Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Picture(Contract):
    id: int
    sha256: str
    path: str


class Candidate(Contract):
    a: int
    b: int
    score: float = Field(ge=0, le=1)


class Result(Contract):
    protocol: Literal["naiwa.duplicates.v1"]
    model_version: str
    processed: list[int]
    pairs: list[Candidate]

    @model_validator(mode="after")
    def validate_pairs(self):
        ids = set(self.processed)
        if len(ids) != len(self.processed):
            raise ValueError("processed 中的 ID 不能重复")
        seen = set()
        for pair in self.pairs:
            a, b = sorted((pair.a, pair.b))
            if a == b or a not in ids or b not in ids or (a, b) in seen:
                raise ValueError(f"无效或重复的图片对 {a}, {b}")
            seen.add((a, b))
            pair.a, pair.b = a, b
        self.pairs.sort(key=lambda pair: (-pair.score, pair.a, pair.b))
        return self

    def check(self, version: str, pictures: list[Picture]) -> None:
        if self.model_version != version:
            raise ValueError("模型返回的 model_version 与配置不一致")
        if sorted(self.processed) != sorted(item.id for item in pictures):
            raise ValueError("processed 与本次扫描集合不一致，拒绝不完整的结果")


def fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_cancel(stop: Event | None) -> None:
    if stop and stop.is_set():
        raise CancelledError


def pictures_in(engine: Engine, root: Path, stop: Event | None = None) -> list[Picture]:
    with Session(engine) as db:
        query = select(ArchiveItem).where(ArchiveItem.visible(), ArchiveItem.extension != "gif").options(raiseload("*"))
        rows = db.scalars(query.order_by(ArchiveItem.id)).all()
    pictures = []
    for item in rows:
        check_cancel(stop)
        path = root / item.media_key("original")
        if (path.parent != root / "original" or path.parent.is_symlink() or path.is_symlink()
                or not path.is_file() or fingerprint(path) != item.sha256):
            raise ValueError(f"图片 {item.id} 原图缺失、路径异常或内容已变化，请检查图库")
        pictures.append(Picture(id=item.id, sha256=item.sha256, path=str(path)))
    return pictures


@dataclass(frozen=True)
class Adapter:
    python: Path
    script: Path
    version: str
    timeout: int = 1800

    def identity(self) -> str:
        data = [PROTOCOL, self.version, fingerprint(self.script)]
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()

    def run(self, pictures: list[Picture], cache: Path, *, full: bool, sample: bool = False,
            stop: Event | None = None) -> Result:
        cache.mkdir(parents=True, exist_ok=True)
        request = {
            "protocol": PROTOCOL, "model_version": self.version, "sample": sample,
            "full": full, "cache_dir": str(cache), "images": [item.model_dump() for item in pictures],
        }
        # Only pass environment needed by the runtime. Bun loads the project's .env into its own process.
        keys = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR",
                "LANG", "LOCALAPPDATA", "CUDA_VISIBLE_DEVICES")
        env = {key: os.environ[key] for key in keys if key in os.environ}
        check_cancel(stop)
        # A file for stdin lets the parent stop a worker even if it never starts reading.
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:
            source.write(json.dumps(request).encode())
            source.seek(0)
            with subprocess.Popen([str(self.python), "-B", "-X", "utf8", str(self.script)],
                                  cwd=self.script.parent, stdin=source, stdout=output, env=env) as child:
                deadline = monotonic() + self.timeout
                try:
                    while child.poll() is None:
                        check_cancel(stop)
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            raise ValueError(f"查重超时（{self.timeout} 秒）")
                        try:
                            child.wait(timeout=min(0.2, remaining))
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if child.poll() is None:
                        child.kill()
            check_cancel(stop)
            if child.returncode:
                raise ValueError(f"查重进程失败，exit code {child.returncode}")
            if output.tell() > 32 * 1024 * 1024:
                raise ValueError("查重结果超过 32 MiB，请仅返回候选对")
            output.seek(0)
            try:
                result = Result.model_validate_json(output.read())
            except ValidationError as exc:
                raise ValueError("查重响应格式错误：" + str(exc.errors(include_input=False)[0]["msg"])) from exc
        result.check(self.version, pictures)
        return result


class Report(Contract):
    adapter: str
    snapshot: str
    result: Result


def snapshot(pictures: list[Picture]) -> str:
    return snapshot_ids([(item.id, item.sha256) for item in pictures])


def snapshot_ids(keys: list[tuple[int, str]]) -> str:
    return hashlib.sha256(json.dumps(keys).encode()).hexdigest()


def active_images(db: Session) -> list[tuple[int, str]]:
    query = select(ArchiveItem.id, ArchiveItem.sha256).where(ArchiveItem.visible(), ArchiveItem.extension != "gif")
    return [(item_id, digest) for item_id, digest in db.execute(query.order_by(ArchiveItem.id))]


def check_snapshot(db: Session, report: Report, stop: Event | None) -> None:
    if snapshot_ids(active_images(db)) != report.snapshot:
        raise ValueError("扫描期间图库发生变化，请重试")
    check_cancel(stop)


def save(engine: Engine, report: Report, path: Path, stop: Event | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        name = Path(temp.name)
    try:
        name.write_text(report.model_dump_json(), encoding="utf-8")
        # 原图校验和报告写入临时文件都在锁外，锁内只核对在架图片并替换报告。
        with Session(engine) as db, db.begin():
            lock_writes(db)
            check_snapshot(db, report, stop)
            name.replace(path)
    finally:
        name.unlink(missing_ok=True)


def scan_report(engine: Engine, root: Path, directory: Path, adapter: Adapter, *,
                full: bool = False, report_only: bool = False, stop: Event | None = None) -> tuple[Report, bool]:
    identity = adapter.identity()
    pictures = pictures_in(engine, root, stop)
    current = snapshot(pictures)
    path = directory / "report.json"
    if not full and path.is_file():
        try:
            saved = Report.model_validate_json(path.read_bytes())
        except ValidationError as exc:
            raise ValueError("缓存报告损坏，请用 --full 重扫") from exc
        if saved.adapter == identity and saved.snapshot == current:
            saved.result.check(adapter.version, pictures)
            with Session(engine) as db:
                check_snapshot(db, saved, stop)
            return saved, True
    if report_only:
        raise ValueError("尚无当前图库和模型版本的有效报告，请先运行 bun run duplicates:scan")
    if len(pictures) < 2:
        result = Result(protocol="naiwa.duplicates.v1", model_version=adapter.version,
                        processed=[item.id for item in pictures], pairs=[])
    else:
        result = adapter.run(pictures, directory / "features" / identity, full=full, stop=stop)
    # A long inference must not publish IDs for pictures replaced or taken offline during the scan.
    if pictures_in(engine, root, stop) != pictures or adapter.identity() != identity:
        raise ValueError("扫描期间图库或模型脚本发生变化，请重试")
    check_cancel(stop)
    report = Report(adapter=identity, snapshot=current, result=result)
    save(engine, report, path, stop)
    return report, False


def scan(engine: Engine, root: Path, directory: Path, adapter: Adapter, *,
         full: bool = False, report_only: bool = False) -> tuple[Result, bool]:
    report, cached = scan_report(engine, root, directory, adapter, full=full, report_only=report_only)
    return report.result, cached


def report_directory(engine: Engine, root: Path) -> Path:
    url = engine.url
    key = json.dumps([str(root), url.host, url.port, url.database])
    return PROJECT / ".naiwa-duplicates" / hashlib.sha256(key.encode()).hexdigest()[:24]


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
