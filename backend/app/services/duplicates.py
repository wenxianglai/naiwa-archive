"""Local, versioned file-to-pairs adapter. Never changes the archive or recommendation ranking."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, raiseload

from app.models import ArchiveItem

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


def pictures_in(engine: Engine, root: Path) -> list[Picture]:
    with Session(engine) as db:
        query = select(ArchiveItem).where(ArchiveItem.deleted_at.is_(None)).options(raiseload("*"))
        rows = db.scalars(query.order_by(ArchiveItem.id)).all()
    pictures = []
    for item in rows:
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

    def run(self, pictures: list[Picture], cache: Path, *, full: bool, sample: bool = False) -> Result:
        cache.mkdir(parents=True, exist_ok=True)
        request = {
            "protocol": PROTOCOL, "model_version": self.version, "sample": sample,
            "full": full, "cache_dir": str(cache), "images": [item.model_dump() for item in pictures],
        }
        # Only pass environment needed by the runtime. Bun loads the project's .env into its own process.
        keys = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR",
                "LANG", "LOCALAPPDATA", "CUDA_VISIBLE_DEVICES")
        env = {key: os.environ[key] for key in keys if key in os.environ}
        with tempfile.TemporaryFile() as output:
            try:
                child = subprocess.run(
                    [str(self.python), "-B", "-X", "utf8", str(self.script)], cwd=self.script.parent,
                    input=json.dumps(request).encode(), stdout=output, timeout=self.timeout, env=env,
                )
            except subprocess.TimeoutExpired as exc:
                raise ValueError(f"查重超时（{self.timeout} 秒）") from exc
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
    keys = [(item.id, item.sha256) for item in pictures]
    return hashlib.sha256(json.dumps(keys).encode()).hexdigest()


def save(report: Report, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        name = Path(temp.name)
    try:
        name.write_text(report.model_dump_json(), encoding="utf-8")
        name.replace(path)
    finally:
        name.unlink(missing_ok=True)


def scan(engine: Engine, root: Path, directory: Path, adapter: Adapter, *,
         full: bool = False, report_only: bool = False) -> tuple[Result, bool]:
    identity = adapter.identity()
    pictures = pictures_in(engine, root)
    current = snapshot(pictures)
    path = directory / "report.json"
    if not full and path.is_file():
        try:
            saved = Report.model_validate_json(path.read_bytes())
        except ValidationError as exc:
            raise ValueError("缓存报告损坏，请用 --full 重扫") from exc
        if saved.adapter == identity and saved.snapshot == current:
            saved.result.check(adapter.version, pictures)
            return saved.result, True
    if report_only:
        raise ValueError("尚无当前图库和模型版本的有效报告，请先运行 bun run duplicates:scan")
    if len(pictures) < 2:
        result = Result(protocol="naiwa.duplicates.v1", model_version=adapter.version,
                        processed=[item.id for item in pictures], pairs=[])
    else:
        result = adapter.run(pictures, directory / "features" / identity, full=full)
    # A long inference must not publish IDs for pictures replaced or taken offline during the scan.
    if pictures_in(engine, root) != pictures or adapter.identity() != identity:
        raise ValueError("扫描期间图库或模型脚本发生变化，请重试")
    save(Report(adapter=identity, snapshot=current, result=result), path)
    return result, False
