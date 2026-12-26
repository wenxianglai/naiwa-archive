"""Tells 审核 what the models of naiwa-yolo-model think of the pictures in the inbox. scripts/ask_model.py asks them.

The models need PyTorch, which the admin doesn't have, so it only reads their answers from a file in the inbox folder.
"""
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, ValidationError

from app.services.ingest import Metadata

ANSWERS = ".model.jsonl"


class Opinion(Metadata):
    """One line of the file, with the labels that the models would give the picture."""
    model_config = ConfigDict(extra="ignore")
    digest: str
    answer: Literal["yes", "no", "unsure"]  # Does it show 奶蛙?
    copy_of: str | None = None  # The digest of a picture from an earlier line, or from the library.


def _read(inbox: Path) -> list[Opinion]:
    """Without the file there are no opinions, and a line that can't be read is one opinion less."""
    try:
        lines = (inbox / ANSWERS).read_bytes().splitlines()
    except OSError:
        return []
    opinions = []
    for line in lines:
        try:
            opinions.append(Opinion.model_validate_json(line))
        except ValidationError:
            continue
    return opinions


def add_opinions(pictures: list[dict], inbox: Path, library: dict[str, int]) -> None:
    """Gives each picture that isn't in the library its `model`, and finds copies among the waiting ones. Only one
    picture of several copies stays unmarked: the others have it as `twin`, or as `similar` when it is in the library.
    `library` is digest -> id of the pictures that it shows, also for originals that were replaced."""
    opinions = {}
    originals: dict[str, str] = {}  # digest -> the picture that all of its copies go back to
    for opinion in _read(inbox):
        opinions[opinion.digest] = opinion  # A newer version of the models adds its lines below the old ones.
        originals[opinion.digest] = originals.get(opinion.copy_of, opinion.copy_of) if opinion.copy_of else opinion.digest

    in_library = {originals.get(digest, digest): item_id for digest, item_id in library.items()}
    first: dict[str, str] = {}
    for view in pictures:
        view["model"] = view["twin"] = None
        match = opinions.get(view["digest"])
        if view["state"] == "accepted" or match is None:
            continue
        view["model"] = match.model_dump(include={"answer", "tag", "series"})
        if view["state"] == "rejected":
            continue
        original = originals[match.digest]
        view["similar"] = view["similar"] or in_library.get(original)
        twin = first.setdefault(original, view["digest"])
        if view["similar"] is None and twin != view["digest"]:
            view["twin"] = twin
