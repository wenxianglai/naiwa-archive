"""审核页和批量脚本共用的模型建议缓存。"""
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, ValidationError

from app.services.ingest import Metadata
from scripts.ask_model import light_version

ANSWERS = ".model.jsonl"
LIGHT_ANSWERS = ".model.light.jsonl"


def current_review_version(root: Path, light_models: Path | None = None) -> str | None:
    """只有配置文件不存在时才沿用未安装联合模型的流程。"""
    if light_models:
        return light_version(light_models)
    try:
        return sha256((root / "crawl/review.json").read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


class Opinion(Metadata):
    """One line of the file, with the labels that the models would give the picture."""
    model_config = ConfigDict(extra="ignore")
    digest: str
    answer: Literal["yes", "no", "unsure"]  # Does it show 奶蛙?
    copy_of: str | None = None  # The digest of a picture from an earlier line, or from the library.
    review_version: str | None = None
    indexing: bool = False


def _read(path: Path) -> list[Opinion]:
    """Without the file there are no opinions, and a line that can't be read is one opinion less."""
    try:
        lines = path.read_bytes().splitlines()
    except OSError:
        return []
    opinions = []
    for line in lines:
        try:
            opinions.append(Opinion.model_validate_json(line))
        except ValidationError:
            continue
    return opinions


def save_opinion(inbox: Path, row: dict, *, light_models: Path | None = None) -> None:
    """持有审核锁时保存。重复轮询不追加相同结果。"""
    path = inbox / (LIGHT_ANSWERS if light_models else ANSWERS)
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


def add_opinions(pictures: list[dict], inbox: Path, library: dict[str, int], *,
                 root: Path | None = None, light_models: Path | None = None) -> None:
    """Gives each picture that isn't in the library its `model`, and finds copies among the waiting ones. Only one
    picture of several copies stays unmarked: the others have it as `twin`, or as `similar` when it is in the library.
    `library` is digest -> id of the pictures that it shows, also for originals that were replaced."""
    try:
        version = current_review_version(root, light_models) if root else None
    except OSError:
        version = ""  # 配置暂时不可读，不能确认任何旧结论。
    cache = inbox / (LIGHT_ANSWERS if light_models else ANSWERS)
    opinions = {row.digest: row for row in _read(cache)
                if not light_models or (version and row.review_version == version)}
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
        if view["state"] == "accepted":
            continue
        if match:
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
