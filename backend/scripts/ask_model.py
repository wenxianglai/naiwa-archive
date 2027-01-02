# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["ultralytics==8.4.253", "transformers==5.13.0", "torch==2.14.1", "torchvision==0.29.1"]
# ///
"""为待审图片生成建议，管理员决定是否通过。脚本不会退回或移动图片。
管理端使用 --serve 模式，只计算建议和相似特征，不写入审核意见。
"""
import argparse
import json
import os
import sys
import time
from collections import Counter, deque
from contextlib import redirect_stdout, suppress
from functools import lru_cache
from hashlib import file_digest, sha256
from pathlib import Path
from stat import S_ISREG
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Thread
from typing import BinaryIO

PROJECT = Path(__file__).resolve().parents[2]
RESULTS = ".model.jsonl"  # admin/opinions.py reads it
LOOKS = ".similar.db"  # What each picture looks like, to find copies of it later.
SUFFIXES = {".jpg", ".jpeg", ".png"}
MODELS = ("gallery.json", "naiwa.pt", "similar.pt", "tags.pt", "collections.pt")


def version_of(models: Path, names: tuple[str, ...] = MODELS) -> str:
    """Differs after every change of a model. A new version looks at all pictures again."""
    return sha256(b"".join(sha256((models / "model" / name).read_bytes()).digest() for name in names)).hexdigest()[:12]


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


def static_for_model(stream: BinaryIO) -> bool:
    # This script also runs in a separate ML environment, without the admin package.
    header = stream.read(8)
    if header.startswith((b"GIF87a", b"GIF89a")):
        return False
    if header != b"\x89PNG\r\n\x1a\n":
        return True
    from PIL import Image
    stream.seek(0)
    try:
        with Image.open(stream, formats=["PNG"]) as image:
            return image.get_format_mimetype() == "image/png" and not getattr(image, "is_animated", False)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return False


def digest_of(path: Path) -> str | None:
    """None when nobody can read the file, for example because it was just moved."""
    try:
        with path.open("rb") as stream:
            if not static_for_model(stream):
                return None
            stream.seek(0)
            return file_digest(stream, "sha256").hexdigest()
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


def load_classifier(models: Path, *, people: Path | None = None):
    """共享检测、标签和合集推理。独立使用时无需查重模型或相似图片索引。"""
    os.environ.setdefault("YOLO_OFFLINE", "true")  # Without it, ultralytics reports how it is used.
    sys.path.insert(0, str(models / "scripts"))
    import collect  # type: ignore[import-not-found]
    import tag  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]
    from gallery_check import Checker  # type: ignore[import-not-found]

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
    tagger = tag.Tagger(checker=checker) if people is None else tag.Tagger(checker=checker, people=people)
    collector = collect.Collector(tagger=tagger)

    def predict(path: Path) -> dict:
        checker.check.cache_clear()
        seen = checker.check(path)
        answer = {"answer": seen["answer"], "score": seen["score"]}
        if seen["score"] is None:
            return answer
        return {**answer, "tag": tagger.tag(path)["tag"], "series": collector.collect(path)["title"]}

    return checker, tagger.device, predict


def load(models: Path, looks: Path, indexed: set[str] | None = None):
    """Opens the four models. The first function remembers what a library picture looks like. The second one asks about
    a new picture, and compares it with the ones in `known`, by digest."""
    checker, device, predict = load_classifier(models)
    from similar import Similar  # type: ignore[import-not-found]

    similar = Similar(db=looks, device=device)
    similar.checker = checker
    if indexed is not None:
        names, ids, _, _ = similar.load()
        indexed.update(name for name, pid in zip(names, ids) if name == pid)

    def remember(digest: str, path: Path) -> None:
        checker.check.cache_clear()  # 同名文件可能已换成另一张图。
        with suppress(ValueError):  # The file can't be opened.
            similar.add(path, digest)

    def copy_of(digest: str, known) -> str | None:
        """The known picture that is the same one, for example saved again, cropped or as a screenshot."""
        names, ids, _, looks = similar.load()
        scores = dict(zip(names, looks @ looks[names.index(digest)]))
        same = [name for name, pid in zip(names, ids)
                if name == pid and name != digest and name in known and scores[name] >= similar.same
                and (indexed is None or digest_of(known[name]) == name)]
        return max(same, key=scores.__getitem__, default=None)

    @lru_cache(maxsize=128)
    def classify(digest: str, path: Path) -> dict:
        row = predict(path)
        if row["score"] is None:
            return row
        similar.add(path, digest)
        if indexed is not None and digest_of(path) != digest:
            raise ValueError("推理期间图片已改变")
        return row

    def ask(digest: str, path: Path, known) -> dict:
        answer = classify(digest, path)
        if answer["score"] is None:
            return answer
        return {**answer, "copy_of": copy_of(digest, known)}

    return remember, ask


class Reviewer:
    """推理和后台建索引共用一份模型，按顺序使用，查重只考虑仍在两个目录中的图片。"""

    def __init__(self, models: Path, inbox: Path, library: Path):
        self.version = version_of(models)
        self.inbox = inbox.resolve()
        self.originals = library / "original"
        self.indexed: set[str] = set()
        if (inbox / LOOKS).is_symlink() or self.originals.is_symlink():
            raise ValueError("图片索引或原图目录不能是符号链接")
        self.remember, self.ask = load(models, inbox / LOOKS, self.indexed)
        self.pending: deque[tuple[str, Path]] = deque()

    @staticmethod
    @lru_cache(maxsize=16384)
    def fingerprint(path: Path, size: int, modified: int) -> str | None:
        return digest_of(path)

    def pictures(self, folder: Path) -> dict[str, Path]:
        pictures = {}
        if folder.is_dir():
            with os.scandir(folder) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    if path.name.startswith(".") or path.suffix.lower() not in SUFFIXES:
                        continue
                    with suppress(FileNotFoundError):
                        if entry.is_file(follow_symlinks=False):
                            stat = entry.stat()
                            if digest := self.fingerprint(path, stat.st_size, stat.st_mtime_ns):
                                pictures[digest] = path
        return pictures

    def index_one(self) -> None:
        digest, path = self.pending.popleft()
        if not path.is_symlink() and digest_of(path) == digest:
            try:
                self.remember(digest, path)
            except OSError:
                return  # 图片被移走了，下个请求会重新检查两个目录。
            if digest_of(path) == digest:
                self.indexed.add(digest)

    def review(self, request) -> dict:
        if not isinstance(request, dict) or not isinstance(request.get("path"), str):
            return {"error": "审核请求格式不正确"}
        path, digest = Path(request["path"]), request.get("digest")
        if (not isinstance(digest, str) or not path.is_absolute() or path.parent.resolve() != self.inbox
                or path.name.startswith(".") or path.suffix.lower() not in SUFFIXES or path.is_symlink()
                or digest_of(path) != digest):
            return {"error": "待审图片不存在或内容已改变"}
        known = self.pictures(self.originals)
        if digest in known:
            return {"error": "该图片已在图库中"}
        known.update(self.pictures(self.inbox))
        known.pop(digest, None)
        self.pending = deque((key, file) for key, file in known.items() if key not in self.indexed)
        # 小目录一次完成，大目录先返回分类、标签和合集。其余特征在等请求时逐张补齐。
        for _ in range(min(3, len(self.pending))):
            self.index_one()
        answer = self.ask(digest, path, known)
        if path.is_symlink() or digest_of(path) != digest:
            return {"error": "待审图片不存在或内容已改变"}
        if answer.get("score") is None:
            return {"error": "模型无法读取这张图片"}
        self.indexed.add(digest)
        return {"digest": digest, "model": self.version, "version": self.version,
                "indexing": bool(self.pending), **answer}


def serve(models: Path, inbox: Path, library: Path, source: BinaryIO, output: BinaryIO) -> int:
    """一行请求对应一行答复。模型可能打印加载进度，标准输出只保留 UTF-8 JSON。"""
    requests: Queue[bytes | None] = Queue()
    lines = iter(source)

    def read_requests() -> None:
        try:
            for line in lines:
                requests.put(line)
        finally:
            requests.put(None)

    with redirect_stdout(sys.stderr):
        # Windows 下另一线程阻塞读取 stdin 时，首次导入模型的原生库可能卡住。
        # 先同步处理首次推理，只有需要在空闲时补建索引才并发等候输入。
        reading = False
        reviewer = None
        while True:
            if not reading and reviewer and reviewer.pending:
                Thread(target=read_requests, daemon=True).start()
                reading = True
            try:
                line = requests.get(block=not (reviewer and reviewer.pending)) if reading else next(lines, None)
            except Empty:
                assert reviewer is not None
                try:
                    reviewer.index_one()
                except Exception as exc:
                    print(f"相似索引更新失败：{type(exc).__name__}", file=sys.stderr)
                    reviewer.pending.clear()  # 下次请求再试，先等候前台审核。
                continue
            if line is None:
                return 0
            try:
                request = json.loads(line)
            except ValueError:
                result = {"error": "审核请求格式不正确"}
            else:
                try:
                    if reviewer is None:
                        reviewer = Reviewer(models, inbox, library)
                    result = reviewer.review(request)
                except Exception as exc:
                    print(f"审核推理失败：{type(exc).__name__}", file=sys.stderr)
                    result = {"error": "模型加载失败，请检查模型文件和运行环境" if reviewer is None else "模型推理失败，请稍后重试"}
            output.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
            output.flush()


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
    parser.add_argument("--inbox", type=Path, default=PROJECT / "inbox", help="图片的文件夹，默认是项目里的 inbox/")
    parser.add_argument("--library", type=Path, default=PROJECT / "storage" / "postgres",
                        help="图库的文件夹，就是 .env 里的 NAIWA_STORAGE，默认是 storage/postgres。用来找馆里已经有的图片")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true", help="逐行读写审核建议，不移动图片，也不写入审核意见")
    mode.add_argument("--prepare", action="store_true", help="准备审核模型，不扫描图库或移动任何图片")
    args = parser.parse_args()
    if args.serve and args.light:
        if not args.models:
            parser.error("--serve 需要 --light 和 --models")
        return serve_light(args.models.resolve(), args.inbox.resolve())
    if args.light or (__package__ and not args.models and not args.serve and not args.prepare):
        if not __package__:
            sys.path.insert(0, str(PROJECT / "backend"))
        from admin.light_review import LightReview
        from app.light_models import light_models

        models = args.models or light_models()
        if models:
            try:
                return LightReview(args.library, args.inbox, models).scan_once()
            except (OSError, ValueError) as exc:
                print(f"无法完成轻量扫描，请检查模型和目录。{exc}", file=sys.stderr)
                return 1
        if args.light:
            parser.error("请先安装轻量模型，或用 --models 指定模型文件夹")
    args.models = args.models or PROJECT.parent / "naiwa-yolo-model"
    if args.prepare:
        with TemporaryDirectory() as folder:
            load(args.models.resolve(), Path(folder) / LOOKS)
        print("审核模型已就绪")
        return 0
    if args.serve:
        return serve(args.models, args.inbox, args.library, sys.stdin.buffer, sys.stdout.buffer)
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
