"""审核页和批量脚本共用的模型建议缓存。"""
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field, ValidationError

from app.services.ingest import Metadata
from scripts.ask_model import light_version

ANSWERS = ".model.jsonl"
LIGHT_ANSWERS = ".model.light.jsonl"
Answer = Literal["yes", "no", "unsure"]


def current_review_version(root: Path) -> str | None:
    """只有配置文件不存在时才沿用未安装联合模型的流程。"""
    try:
        return sha256((root / "crawl/review.json").read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


class Opinion(Metadata):
    """One line of the file, with the labels that the models would give the picture."""
    model_config = ConfigDict(extra="ignore")
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    answer: Answer
    copy_of: str | None = None  # The digest of a picture from an earlier line, or from the library.
    review_version: str | None = None
    indexing: bool = False
    model: str | None = None
    score: float | None = None


def _read(path: Path, digest: str | None = None) -> list[Opinion]:
    """Without the file there are no opinions, and a line that can't be read is one opinion less."""
    try:
        lines = path.read_bytes().splitlines() if not path.is_symlink() and path.is_file() else []
    except OSError:
        return []
    opinions = []
    key = digest.encode() if digest else None
    for line in lines:
        if not line or (key and key not in line):
            continue
        try:
            opinions.append(Opinion.model_validate_json(line))
        except ValidationError:
            continue
    return opinions


def completed_answers(inbox: Path, version: str, digest: str | None = None) -> dict[str, Answer]:
    """先取每张图最后一条建议，再核对版本。"""
    latest = {row.digest: row for row in _read(inbox / LIGHT_ANSWERS, digest)}
    return {key: row.answer for key, row in latest.items() if row.review_version == version and not row.indexing}


def light_answers(inbox: Path, models: Path | None) -> tuple[str | None, dict[str, Answer]]:
    if models is not None:
        try:
            version = light_version(models)
            return version, completed_answers(inbox, version)
        except OSError:
            pass
    return None, {}


def save_opinion(inbox: Path, row: dict) -> None:
    """持有审核锁时保存。重复轮询不追加相同结果。"""
    path = inbox / ANSWERS
    if path.is_symlink():
        raise OSError("审核缓存不能是符号链接")
    if path.is_file():
        for raw in reversed(path.read_bytes().splitlines()):
            if row["digest"].encode() not in raw:
                continue
            try:
                previous = json.loads(raw)
            except ValueError:
                continue
            if isinstance(previous, dict) and previous.get("digest") == row["digest"]:
                if previous == row:
                    return
                break
    with path.open("ab") as output:
        output.write(b"\n" + json.dumps(row, ensure_ascii=False, allow_nan=False).encode() + b"\n")


def supports_model(picture: dict) -> bool:
    # Older call sites pass only a digest and state for known static images.
    return picture.get("media_type") != "gif" and picture.get("width") != 0


def add_opinions(pictures: list[dict], inbox: Path, library: dict[str, int], *,
                 root: Path | None = None, models: Path | None = None) -> None:
    """Gives each picture that isn't in the library its `model`, and finds copies among the waiting ones. Only one
    picture of several copies stays unmarked: the others have it as `twin`, or as `similar` when it is in the library.
    `library` is digest -> id of the pictures that it shows, also for originals that were replaced."""
    excluded = {view["digest"] for view in pictures if not supports_model(view)}
    opinions = {opinion.digest: opinion for opinion in _read(inbox / ANSWERS)
                if opinion.digest not in excluded and opinion.copy_of not in excluded}
    _, answers = light_answers(inbox, models)
    try:
        version = current_review_version(root) if root else None
    except OSError:
        version = ""  # 配置暂时不可读，不能确认任何旧结论。
    originals: dict[str, str] = {}

    def original_of(key: str) -> str:
        while key in originals:
            if originals[key] in originals:
                originals[key] = originals[originals[key]]
            key = originals[key]
        return key

    # 先看到的图片可能指向尚未审核的副本。合并重复组，避免双向引用造成循环。
    for opinion in opinions.values():
        if opinion.copy_of:
            a, b = original_of(opinion.digest), original_of(opinion.copy_of)
            if a != b:
                originals[a] = b
    in_library = {original_of(digest): item_id for digest, item_id in library.items()}
    first: dict[str, str] = {}
    for view in pictures:
        view["model"] = view["twin"] = None
        match = opinions.get(view["digest"])
        if view["state"] == "accepted" or view["digest"] in excluded:
            continue
        if models is not None:
            if answer := answers.get(view["digest"]):
                view["model"] = {"answer": answer, "tag": [], "series": None}
        elif match:
            view["indexing"] = match.indexing
            view["model"] = match.model_dump(include={"answer", "tag", "series"})
            if version is not None and (not version or match.review_version != version):
                view["model"]["answer"] = "unsure"
        if view["state"] == "rejected":
            continue
        original = original_of(view["digest"])
        view["similar"] = view["similar"] or in_library.get(original)
        twin = first.setdefault(original, view["digest"])
        if view["similar"] is None and twin != view["digest"]:
            view["twin"] = twin
