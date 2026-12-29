# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["ultralytics==8.4.253", "transformers==5.13.0", "torch==2.14.1", "torchvision==0.29.1"]
# ///
"""Shows the pictures in inbox/ to the four models of naiwa-yolo-model. 审核 in the admin then says what they think.

Run it in the project folder with uv run backend/scripts/ask_model.py. uv gives it a Python and a PyTorch of its own,
so the backend needs neither. It adds one line per picture to inbox/.model.jsonl, and it can stop and go on at any time.
A picture that is clearly not 奶蛙 moves to 退回 by itself.

管理端使用 --serve。这个模式只计算建议和相似特征，不写审核意见，也不移动图片。
轻量环境用 Python 直接运行 --light --serve 或 --light --prepare，只判断是否有奶蛙。
"""
import argparse
import json
import os
import sys
import time
from collections import Counter, deque
from contextlib import redirect_stdout, suppress
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Thread
from typing import TYPE_CHECKING, BinaryIO

if TYPE_CHECKING or __package__:
    from .inbox_files import move_copies, review_lock
else:
    from inbox_files import move_copies, review_lock

PROJECT = Path(__file__).resolve().parents[2]
RESULTS = ".model.jsonl"  # admin/opinions.py reads it
LOOKS = ".similar.db"  # What each picture looks like, to find copies of it later.
SUFFIXES = {".jpg", ".jpeg", ".png"}
MODELS = ("gallery.json", "naiwa.pt", "similar.pt", "tags.pt", "collections.pt")
LIGHT_MODELS = ("student/detect.json", "student/detect.onnx")
RETURNED = Path("退回", "不是奶蛙")  # admin/inbox.py moves a picture there when somebody returns it for this reason.


def version_of(models: Path) -> str:
    """Differs after every change of a model. A new version looks at all pictures again."""
    return sha256(b"".join(sha256((models / "model" / name).read_bytes()).digest() for name in MODELS)).hexdigest()[:12]


@lru_cache(maxsize=8)
def _weight_digest(path: Path, size: int, modified: int, inode: int) -> bytes:
    return sha256(path.read_bytes()).digest()


def light_version(models: Path) -> str:
    """轮询时只在权重文件变化后重新计算摘要。"""
    folder = models / "model/student"
    weights = folder / "detect.onnx"
    stat = weights.stat()
    digest = _weight_digest(weights, stat.st_size, stat.st_mtime_ns, stat.st_ino)
    return "light-" + sha256(digest + (folder / "detect.json").read_bytes()).hexdigest()


def load_light(models: Path):
    sys.path.insert(0, str(models / "scripts"))
    from student_detect import Checker  # type: ignore[import-not-found]

    return Checker()


def digest_of(path: Path) -> str | None:
    """None when nobody can read the file, for example because it was just moved."""
    try:
        return sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def pictures_in(folder: Path) -> dict[str, list[Path]]:
    """只读第一层目录。相同内容只推理一次，退回时保留每份文件。"""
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


def send_back(paths: list[Path], digest: str, originals: Path | None = None) -> bool:
    """推理结束后，在审核锁内核对图库和每份待审文件。"""
    inbox = paths[0].parent
    try:
        with review_lock(inbox):
            # 推理时有人通过了这张图。原图按字节保存，只有大小相同的才需要重读。
            if originals is not None and originals.is_dir():
                size = paths[0].stat().st_size
                for original in originals.iterdir():
                    if original.suffix.lower() in SUFFIXES and original.stat().st_size == size:
                        if sha256(original.read_bytes()).hexdigest() == digest:
                            return False
            move_copies(paths, inbox / RETURNED, digest)
    except OSError:
        return False  # Another program has the file open. The picture stays on 审核, which shows the answer.
    return True


def load(models: Path, looks: Path, indexed: set[str] | None = None):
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
        checker.check.cache_clear()
        seen = checker.check(path)
        answer = {"answer": seen["answer"], "score": seen["score"]}
        if seen["score"] is None:
            return answer
        similar.add(path, digest)
        row = {**answer, "tag": tagger.tag(path)["tag"], "series": collector.collect(path)["title"]}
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

    def __init__(self, models: Path, inbox: Path, library: Path, *, light: bool = False):
        self.inbox = inbox.resolve()
        self.pending: deque[tuple[str, Path]] = deque()
        self.version = light_version(models) if light else version_of(models)
        self.checker = load_light(models) if light else None
        if self.checker is not None:
            return
        self.originals = library / "original"
        self.indexed: set[str] = set()
        if (inbox / LOOKS).is_symlink() or self.originals.is_symlink():
            raise ValueError("图片索引或原图目录不能是符号链接")
        self.remember, self.ask = load(models, inbox / LOOKS, self.indexed)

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

    def _classify(self, digest: str, path: Path) -> dict:
        if self.checker is not None:
            seen = self.checker.check(path)
            return {"answer": seen["answer"], "score": seen["score"]}
        known = self.pictures(self.originals)
        if digest in known:
            return {"error": "该图片已在图库中"}
        known.update(self.pictures(self.inbox))
        known.pop(digest, None)
        self.pending = deque((key, file) for key, file in known.items() if key not in self.indexed)
        # 小目录一次完成，大目录先返回分类、标签和合集。其余特征在等请求时逐张补齐。
        for _ in range(min(3, len(self.pending))):
            self.index_one()
        return self.ask(digest, path, known)

    def review(self, request) -> dict:
        if not isinstance(request, dict) or not isinstance(request.get("path"), str):
            return {"error": "审核请求格式不正确"}
        path, digest = Path(request["path"]), request.get("digest")
        if (not isinstance(digest, str) or not path.is_absolute() or path.parent.resolve() != self.inbox
                or path.name.startswith(".") or path.suffix.lower() not in SUFFIXES or path.is_symlink()
                or digest_of(path) != digest):
            return {"error": "待审图片不存在或内容已改变"}
        answer = self._classify(digest, path)
        if "error" in answer:
            return answer
        if path.is_symlink() or digest_of(path) != digest:
            return {"error": "待审图片不存在或内容已改变"}
        if answer.get("score") is None:
            return {"error": "模型无法读取这张图片"}
        if self.checker is None:
            self.indexed.add(digest)
        return {"digest": digest, "model": self.version, "version": self.version,
                "indexing": bool(self.pending), **answer}


def serve(models: Path, inbox: Path, library: Path, source: BinaryIO, output: BinaryIO, *, light: bool = False) -> int:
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
                        reviewer = Reviewer(models, inbox, library, light=light)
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
    parser = argparse.ArgumentParser(description="让模型先看一遍等审核的图片。结果写进 inbox/.model.jsonl，后台的审核页会读它")
    parser.add_argument("--models", type=Path, default=PROJECT.parent / "naiwa-yolo-model",
                        help="naiwa-yolo-model 的文件夹，默认在项目文件夹的旁边")
    parser.add_argument("--inbox", type=Path, default=PROJECT / "inbox", help="图片的文件夹，默认是项目里的 inbox/")
    parser.add_argument("--library", type=Path, default=PROJECT / "storage" / "postgres",
                        help="图库的文件夹，就是 .env 里的 NAIWA_STORAGE，默认是 storage/postgres。用来找馆里已经有的图片")
    parser.add_argument("--light", action="store_true", help="只使用轻量检测模型，须搭配 --serve 或 --prepare")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true", help="逐行读写审核建议，不移动图片，也不写入审核意见")
    mode.add_argument("--prepare", action="store_true", help="准备审核模型，不扫描图库或移动任何图片")
    args = parser.parse_args()
    if args.light and not (args.prepare or args.serve):
        parser.error("--light 只支持 --serve 或 --prepare")
    if args.prepare:
        if args.light:
            load_light(args.models.resolve())
        else:
            with TemporaryDirectory() as folder:
                load(args.models.resolve(), Path(folder) / LOOKS)
        print("审核模型已就绪")
        return 0
    if args.serve:
        return serve(args.models, args.inbox, args.library, sys.stdin.buffer, sys.stdout.buffer, light=args.light)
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
    returned: set[str] = set()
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
                    was_no = before.get(digest, {}).get("answer") == "no"  # Then somebody has brought it back since.
                    if row["answer"] == "no" and not was_no:
                        if send_back(waiting[digest], digest, args.library / "original"):
                            returned.add(digest)
        except KeyboardInterrupt:
            print("\n停下了。看过的都存好了，再运行一次会接着看")
            status = 130
    count = Counter(answers.get(digest) for digest in waiting)
    print(f"是奶蛙 {count['yes']} 张，说不准 {count['unsure']} 张，不是奶蛙 {count['no']} 张。刷新后台的审核页，就看得到")
    if returned:
        # 推理期间可能有新副本进入待审目录。整批结束后只核对一次。
        returned.difference_update(pictures_in(args.inbox))
    if returned:
        print(f"不是奶蛙的 {len(returned)} 张已经退回。请在“已退回”里看一眼，不对的可以重新审核")
    return status


if __name__ == "__main__":
    sys.exit(main())
