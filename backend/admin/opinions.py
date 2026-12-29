"""审核页只读模型建议。轻量版单独缓存，旧版的重复提示仍然有效。"""
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field, ValidationError

from app.services.ingest import Metadata
from scripts.ask_model import light_version

ANSWERS = ".model.jsonl"
LIGHT_ANSWERS = ".model.light.jsonl"
Answer = Literal["yes", "no", "unsure"]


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


def add_opinions(pictures: list[dict], inbox: Path, library: dict[str, int], *, models: Path | None = None) -> None:
    """Gives each picture that isn't in the library its `model`, and finds copies among the waiting ones. Only one
    picture of several copies stays unmarked: the others have it as `twin`, or as `similar` when it is in the library.
    `library` is digest -> id of the pictures that it shows, also for originals that were replaced."""
    opinions = {}
    originals: dict[str, str] = {}  # digest -> the picture that all of its copies go back to
    for opinion in _read(inbox / ANSWERS):
        opinions[opinion.digest] = opinion  # A newer version of the models adds its lines below the old ones.
        originals[opinion.digest] = originals.get(opinion.copy_of, opinion.copy_of) if opinion.copy_of else opinion.digest

    in_library = {originals.get(digest, digest): item_id for digest, item_id in library.items()}
    _, answers = light_answers(inbox, models)
    first: dict[str, str] = {}
    for view in pictures:
        view["model"] = view["twin"] = None
        if view["state"] == "accepted":
            continue
        match = opinions.get(view["digest"])
        if models is not None:
            if answer := answers.get(view["digest"]):
                view["model"] = {"answer": answer, "tag": [], "series": None}
        elif match:
            view["model"] = match.model_dump(include={"answer", "tag", "series"})
        if view["state"] == "rejected" or match is None:
            continue
        original = originals[match.digest]
        view["similar"] = view["similar"] or in_library.get(original)
        twin = first.setdefault(original, view["digest"])
        if view["similar"] is None and twin != view["digest"]:
            view["twin"] = twin
