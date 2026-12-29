# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["ultralytics==8.4.253", "transformers==5.13.0", "torch==2.14.1", "torchvision==0.29.1"]
# ///
"""在 backend/ 用后端环境运行 python -m scripts.ask_model --light，补齐轻量版角色建议。
旧版四模型可在项目根目录运行 uv run backend/scripts/ask_model.py。
所有建议都留给管理员复核，脚本不会移动文件或作出审核决定。
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from contextlib import redirect_stdout, suppress
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from stat import S_ISREG

PROJECT = Path(__file__).resolve().parents[2]
RESULTS = ".model.jsonl"  # admin/opinions.py reads it
LOOKS = ".similar.db"  # What each picture looks like, to find copies of it later.
SUFFIXES = {".jpg", ".jpeg", ".png"}
MODELS = ("gallery.json", "naiwa.pt", "similar.pt", "tags.pt", "collections.pt")


def version_of(models: Path) -> str:
    """Differs after every change of a model. A new version looks at all pictures again."""
    return sha256(b"".join(sha256((models / "model" / name).read_bytes()).digest() for name in MODELS)).hexdigest()[:12]


@lru_cache(maxsize=8)
def _weight_digest(path: Path, size: int, modified: int, inode: int) -> bytes:
    return sha256(path.read_bytes()).digest()


def light_version(models: Path) -> str:
    """与已有的轻量建议缓存共用版本号。轮询时仅在权重变化后重新计算摘要。"""
    folder = models / "model/student"
    weights = folder / "detect.onnx"
    stat = weights.stat()
    digest = _weight_digest(weights, stat.st_size, stat.st_mtime_ns, stat.st_ino)
    return "light-" + sha256(digest + (folder / "detect.json").read_bytes()).hexdigest()


def serve_light(models: Path, inbox: Path) -> int:
    """独立推理环境只读取待审图，每行返回一条结果。缓存由调用方核对后写入。"""
    output = sys.stdout
    with redirect_stdout(sys.stderr):
        version = light_version(models)
        sys.path.insert(0, str(models / "scripts"))
        from student_detect import Checker  # type: ignore[import-not-found]

        checker = Checker()
        for line in sys.stdin:
            row = None
            try:
                digest, name = json.loads(line)
                path = inbox / name
                if (path.parent == inbox and not name.startswith(".") and path.suffix.lower() in SUFFIXES
                        and S_ISREG(path.lstat().st_mode) and digest_of(path) == digest):
                    result = checker.check(path)
                    if result["score"] is not None and digest_of(path) == digest:
                        row = dict(digest=digest, model=version, review_version=version,
                                   answer=result["answer"], score=result["score"])
            except Exception as exc:
                print(f"轻量模型未能识别图片，{type(exc).__name__}", file=sys.stderr)
            print(json.dumps(row, allow_nan=False), file=output, flush=True)
    return 0


def digest_of(path: Path) -> str | None:
    """None when nobody can read the file, for example because it was just moved."""
    try:
        return sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def pictures_in(folder: Path) -> dict[str, list[Path]]:
    """只读第一层目录。相同内容只推理一次，保留每份文件。"""
    files = sorted(path for path in (folder.iterdir() if folder.is_dir() else [])
                   if path.suffix.lower() in SUFFIXES and not path.name.startswith(".") and path.is_file())
    groups: dict[str, list[Path]] = {}
    for path in files:
        if digest := digest_of(path):
            groups.setdefault(digest, []).append(path)
    return groups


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
    parser = argparse.ArgumentParser(description="为待审图片生成模型建议，不更改审核状态")
    parser.add_argument("--models", type=Path, help="模型文件夹，使用轻量版时请同时指定 --light")
    parser.add_argument("--light", action="store_true", help="只用轻量版识别奶蛙，结果写入 inbox/.model.light.jsonl")
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--inbox", type=Path, default=PROJECT / "inbox", help="图片的文件夹，默认是项目里的 inbox/")
    parser.add_argument("--library", type=Path, default=PROJECT / "storage" / "postgres",
                        help="图库的文件夹，就是 .env 里的 NAIWA_STORAGE，默认是 storage/postgres。用来找馆里已经有的图片")
    args = parser.parse_args()
    if args.serve:
        if not args.light or not args.models:
            parser.error("--serve 需要 --light 和 --models")
        return serve_light(args.models.resolve(), args.inbox.resolve())
    if args.light or (__package__ and not args.models):
        if not __package__:
            sys.path.insert(0, str(PROJECT / "backend"))
        from admin.auto_review import AutoReview
        from app.light_models import light_models

        models = args.models or light_models()
        if models:
            try:
                return AutoReview(args.library, args.inbox, models).scan_once()
            except (OSError, ValueError) as exc:
                print(f"无法完成轻量扫描，请检查模型和目录。{exc}", file=sys.stderr)
                return 1
        if args.light:
            parser.error("请先安装轻量模型，或用 --models 指定模型文件夹")
    args.models = args.models or PROJECT.parent / "naiwa-yolo-model"
    try:
        version = version_of(args.models)
    except FileNotFoundError:
        print(f"{args.models} 里没有模型。先运行：\n"
              f'git clone --depth 1 https://github.com/JunWeiLi233/naiwa-yolo-model "{args.models}"', file=sys.stderr)
        return 1

    results = args.inbox / RESULTS
    library = {digest: paths[-1] for digest, paths in pictures_in(args.library / "original").items()}
    waiting = {digest: paths for digest, paths in pictures_in(args.inbox).items() if digest not in library}
    before = rows_in(results)
    answers = {digest: row["answer"] for digest, row in before.items() if row["model"] == version}
    left = {digest: paths[-1] for digest, paths in waiting.items() if digest not in answers}
    status = 0
    if left:
        print(f"有 {len(left)} 张新图片，正在打开模型。第一次要下载 1.5 GB", flush=True)
        try:
            remember, ask = load(args.models, args.inbox / LOOKS)
            for digest, path in with_progress(library, "先看图库里的"):
                remember(digest, path)
            with results.open("a", encoding="utf-8") as file:
                print(file=file)  # The program may have been stopped within a line.
                for digest, _, row in look_at(left, {*library, *answers}, ask):
                    answers[digest] = row["answer"]
                    line = json.dumps({"digest": digest, "model": version, **row}, ensure_ascii=False)
                    print(line, file=file, flush=True)
        except KeyboardInterrupt:
            print("\n停下了。看过的都存好了，再运行一次会接着看")
            status = 130
    count = Counter(answers.get(digest) for digest in waiting)
    print(f"是奶蛙 {count['yes']} 张，说不准 {count['unsure']} 张，不是奶蛙 {count['no']} 张。刷新后台的审核页，就看得到")
    return status


if __name__ == "__main__":
    sys.exit(main())
