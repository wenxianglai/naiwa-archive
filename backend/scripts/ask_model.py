# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["ultralytics==8.4.253", "transformers==5.13.0", "torch==2.14.1", "torchvision==0.29.1"]
# ///
"""Shows the pictures in inbox/ to the four models of naiwa-yolo-model. 审核 in the admin then says what they think.

Run it in the project folder with uv run backend/scripts/ask_model.py. uv gives it a Python and a PyTorch of its own,
so the backend needs neither. It adds one line per picture to inbox/.model.jsonl, and it can stop and go on at any time.
A picture that is clearly not 奶蛙 moves to 退回 by itself.
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from contextlib import suppress
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from .inbox_files import checked_file, move_without_overwrite, review_lock
else:
    from inbox_files import checked_file, move_without_overwrite, review_lock

PROJECT = Path(__file__).resolve().parents[2]
RESULTS = ".model.jsonl"  # admin/opinions.py reads it
LOOKS = ".similar.db"  # What each picture looks like, to find copies of it later.
SUFFIXES = {".jpg", ".jpeg", ".png"}
MODELS = ("gallery.json", "naiwa.pt", "similar.pt", "tags.pt", "collections.pt")
RETURNED = Path("退回", "不是奶蛙")  # admin/inbox.py moves a picture there when somebody returns it for this reason.


def version_of(models: Path) -> str:
    """Differs after every change of a model. A new version looks at all pictures again."""
    return sha256(b"".join(sha256((models / "model" / name).read_bytes()).digest() for name in MODELS)).hexdigest()[:12]


def digest_of(path: Path) -> str | None:
    """None when nobody can read the file, for example because it was just moved."""
    try:
        return sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def pictures_in(folder: Path) -> dict[str, Path]:
    """digest -> file. Only the first level, because the rejected pictures are in folders."""
    files = sorted(path for path in (folder.iterdir() if folder.is_dir() else [])
                   if path.suffix.lower() in SUFFIXES and not path.name.startswith(".") and path.is_file())
    return {digest: path for path in files if (digest := digest_of(path))}


def rows_in(results: Path) -> dict[str, dict]:
    """digest -> the newest line about this picture."""
    rows = {}
    for line in results.read_bytes().splitlines() if results.exists() else []:
        try:
            row = json.loads(line)
        except ValueError:
            continue  # An empty line, or one that was cut off.
        rows[row["digest"]] = row
    return rows


def send_back(path: Path, digest: str, originals: Path | None = None) -> bool:
    """Moves the file, like 退回 on 审核. Another file with the same name stays as it is."""
    target = path.parent / RETURNED / path.name
    try:
        with review_lock(path.parent):
            # 推理时有人通过了这张图。原图按字节保存，只有大小相同的才需要重读。
            if originals is not None and originals.is_dir():
                size = path.stat().st_size
                for original in originals.iterdir():
                    if original.suffix.lower() in SUFFIXES and original.stat().st_size == size:
                        if sha256(original.read_bytes()).hexdigest() == digest:
                            return False
            target.parent.mkdir(parents=True, exist_ok=True)
            with checked_file(path, digest) as staged:
                move_without_overwrite(staged, target, digest)
    except OSError:
        return False  # Another program has the file open. The picture stays on 审核, which shows the answer.
    return True


def load(models: Path, looks: Path):
    """Opens the four models. The first function remembers what a library picture looks like. The second one asks about
    a new picture, and compares it with the ones in `known`, by digest."""
    os.environ.setdefault("YOLO_OFFLINE", "true")  # Without it, ultralytics reports how it is used.
    sys.path.insert(0, str(models / "scripts"))
    import collect  # type: ignore[import-not-found]
    import tag  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]
    from gallery_check import Checker  # type: ignore[import-not-found]
    from similar import Similar  # type: ignore[import-not-found]

    # The tag model and the collection model start with the same steps, which take nearly all the time.
    encode = tag.encode
    last: list = []

    def encode_once(vision, views):
        if not last or not torch.equal(last[0], views):
            last[:] = [views, encode(vision, views)]
        return last[1]

    tag.encode = collect.encode = encode_once
    checker = Checker()
    checker.check = lru_cache(maxsize=1)(checker.check)
    tagger = tag.Tagger(checker=checker)
    collector = collect.Collector(tagger=tagger)
    similar = Similar(db=looks, device=tagger.device)
    similar.checker = checker

    def remember(digest: str, path: Path) -> None:
        with suppress(ValueError):  # The file can't be opened.
            similar.add(path, digest)

    def copy_of(digest: str, known) -> str | None:
        """The known picture that is the same one, for example saved again, cropped or as a screenshot."""
        names, _, _, looks = similar.load()
        scores = dict(zip(names, looks @ looks[names.index(digest)]))
        same = [name for name in names if name in known and scores[name] >= similar.same]
        return max(same, key=scores.__getitem__, default=None)

    def ask(digest: str, path: Path, known) -> dict:
        seen = checker.check(path)
        answer = {"answer": seen["answer"], "score": seen["score"]}
        if seen["score"] is None:
            return answer
        remember(digest, path)
        return {**answer, "copy_of": copy_of(digest, known), "tag": tagger.tag(path)["tag"],
                "series": collector.collect(path)["title"]}

    return remember, ask


def with_progress(pictures: dict[str, Path], text: str):
    if not pictures:
        return
    begin = time.monotonic()
    for number, picture in enumerate(pictures.items(), 1):
        yield picture
        minutes = (time.monotonic() - begin) / number * (len(pictures) - number) / 60
        print(f"\r{text} {number} / {len(pictures)} 张，还要 {minutes:.0f} 分钟  ", end="", flush=True)
    print()


def look_at(pictures: dict[str, Path], known: set[str], ask):
    """Yields the pictures with their answers. Somebody can work on 审核 at the same time. A picture that was moved
    meanwhile is left out, because its answer could be about no file, or about another one with the same name."""
    for digest, path in with_progress(pictures, "看了"):
        try:
            answer = ask(digest, path, known)
        except Exception:
            if digest_of(path) == digest:
                raise
            continue
        if digest_of(path) == digest:
            yield digest, path, answer
            known.add(digest)


def main() -> int:
    parser = argparse.ArgumentParser(description="让模型先看一遍等审核的图片。结果写进 inbox/.model.jsonl，后台的审核页会读它")
    parser.add_argument("--models", type=Path, default=PROJECT.parent / "naiwa-yolo-model",
                        help="naiwa-yolo-model 的文件夹，默认在项目文件夹的旁边")
    parser.add_argument("--inbox", type=Path, default=PROJECT / "inbox", help="图片的文件夹，默认是项目里的 inbox/")
    parser.add_argument("--library", type=Path, default=PROJECT / "storage" / "postgres",
                        help="图库的文件夹，就是 .env 里的 NAIWA_STORAGE，默认是 storage/postgres。用来找馆里已经有的图片")
    args = parser.parse_args()
    try:
        version = version_of(args.models)
    except FileNotFoundError:
        print(f"{args.models} 里没有模型。先运行：\n"
              f'git clone --depth 1 https://github.com/JunWeiLi233/naiwa-yolo-model "{args.models}"', file=sys.stderr)
        return 1

    results = args.inbox / RESULTS
    library = pictures_in(args.library / "original")
    waiting = {digest: path for digest, path in pictures_in(args.inbox).items() if digest not in library}
    before = rows_in(results)
    answers = {digest: row["answer"] for digest, row in before.items() if row["model"] == version}
    left = {digest: path for digest, path in waiting.items() if digest not in answers}
    returned = status = 0
    if left:
        print(f"有 {len(left)} 张新图片，正在打开模型。第一次要下载 1.5 GB", flush=True)
        try:
            remember, ask = load(args.models, args.inbox / LOOKS)
            for digest, path in with_progress(library, "先看图库里的"):
                remember(digest, path)
            with results.open("a", encoding="utf-8") as file:
                print(file=file)  # The program may have been stopped within a line.
                for digest, path, row in look_at(left, {*library, *answers}, ask):
                    answers[digest] = row["answer"]
                    line = json.dumps({"digest": digest, "model": version, **row}, ensure_ascii=False)
                    print(line, file=file, flush=True)
                    was_no = before.get(digest, {}).get("answer") == "no"  # Then somebody has brought it back since.
                    if row["answer"] == "no" and not was_no:
                        returned += send_back(path, digest, args.library / "original")
        except KeyboardInterrupt:
            print("\n停下了。看过的都存好了，再运行一次会接着看")
            status = 130
    count = Counter(answers.get(digest) for digest in waiting)
    print(f"是奶蛙 {count['yes']} 张，说不准 {count['unsure']} 张，不是奶蛙 {count['no']} 张。刷新后台的审核页，就看得到")
    if returned:
        print(f"不是奶蛙的 {returned} 张已经退回。请在“已退回”里看一眼，不对的可以重新审核")
    return status


if __name__ == "__main__":
    sys.exit(main())
