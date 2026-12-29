"""内存中的联想词表，未收录的搜索交给按需启动的本机模型。"""
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
import json
import logging
from pathlib import Path
import subprocess
from threading import Lock, Timer
from time import monotonic
from unicodedata import normalize

from app.database import PROJECT, setting
from app.services.finder import Finder, MOST, SPARE, hashes
from app.services.search_models import configured_models

log = logging.getLogger("uvicorn.error")
WORKER = Path(__file__).resolve().parents[2] / "scripts/search_worker.py"
IDLE_SECONDS = 180
TIMEOUT = 12  # 客户端 15 秒超时，给数据库和网络留出时间。


class LocalModel:
    """每个 API 进程最多一个 CPU 子进程。缓存和词表命中无需等待模型启动。"""

    def __init__(self, python: str, index: Path):
        # 模型解释器可能和 uv 设置的后端 PYTHONHOME 属于不同版本。
        self.command = [python, "-E", "-X", "utf8", str(WORKER), str(index)]
        self.lock = Lock()
        self.process: subprocess.Popen[str] | None = None
        self.idle: Timer | None = None
        self.retry_at = 0.0
        self.lookup = lru_cache(maxsize=256)(self._query)

    def _stop(self):
        if self.idle:
            self.idle.cancel()
            self.idle = None
        if self.process:
            child, self.process = self.process, None
            with child:
                child.kill()

    def close(self):
        with self.lock:
            self._stop()

    def _query(self, text: str) -> list[str]:
        with self.lock:
            if monotonic() < self.retry_at:
                raise OSError("模型重试等待中")
            try:
                if not self.process or self.process.poll() is not None:
                    self._stop()
                    self.process = subprocess.Popen(
                        self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        text=True, encoding="utf8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                child = self.process
                if child.stdin is None or child.stdout is None:
                    raise OSError("搜索模型的通信管道不可用")
                if self.idle:
                    self.idle.cancel()
                # 杀掉超时的子进程，管道读操作也就会结束。
                deadline = Timer(TIMEOUT, child.kill)
                deadline.daemon = True
                deadline.start()
                try:
                    print(json.dumps(text), file=child.stdin, flush=True)
                    answer = json.loads(child.stdout.readline())
                    if not isinstance(answer, list):
                        raise ValueError
                finally:
                    deadline.cancel()

                def expire():
                    with self.lock:
                        if self.idle is timer:
                            self._stop()

                timer = self.idle = Timer(IDLE_SECONDS, expire)
                timer.daemon = True
                timer.start()
                return hashes(answer)[:MOST]
            except (OSError, ValueError) as exc:
                self._stop()
                self.retry_at = monotonic() + 30
                log.warning("本地模型不可用，暂时只查词表和图库：%s", type(exc).__name__)
                raise


class HybridFinder:
    def __init__(self, index: Path, python: str):
        data = json.loads(index.with_suffix(".json").read_text("utf8"))
        self.simple = str.maketrans(data["simple"])
        self.emoji = data["emoji"]
        if (not isinstance(self.emoji, dict) or
                not all(isinstance(x["likely"], (int, float)) and isinstance(x["text"], str)
                        and isinstance(x["sha256"], list) for x in data["rows"])):
            raise ValueError("联想词表格式不正确")
        self.known = {x["text"]: hashes(x["sha256"])[:MOST] for x in data["rows"]}
        # 只载入模型项目的纯 Python 拼音匹配模块。search.py 会导入 PyTorch。
        path = index.parents[1] / "scripts/suggest.py"
        spec = spec_from_file_location("naiwa_suggest", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载联想词模块：{path}")
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        self.complete = module.Suggester(data["rows"])
        self.model = LocalModel(python, index)

    def clean(self, text: str) -> str:
        for char, word in self.emoji.items():
            text = text.replace(char, f" {word} ")
        return " ".join(normalize("NFKC", text).lower().translate(self.simple).split())[:80]

    def suggest(self, text: str) -> list[tuple[str, list[str]]]:
        query = self.clean(text)
        if not query or query.isdecimal():
            return []
        return [(row["text"], self.known[row["text"]]) for row in self.complete(query, SPARE)]

    def __call__(self, text: str | None) -> list[str]:
        query = self.clean(text or "")
        if not query or query.isdecimal():
            return []
        if query in self.known:
            return self.known[query]
        try:
            return self.model.lookup(query)
        except (OSError, ValueError):
            return []


def local_finder(index: Path, python: str):
    try:
        return HybridFinder(index, python)
    except (OSError, ValueError, ImportError, KeyError, TypeError, AttributeError, SyntaxError, RuntimeError) as exc:
        log.warning("无法加载本地搜索词表，使用普通搜索：%s", type(exc).__name__)
        return Finder()


def configured_finder(*, demo: bool = False, local: bool = True, project: Path = PROJECT) -> Finder | HybridFinder:
    finder = Finder(setting("NAIWA_SEARCH_URL"))
    # 注入的测试库和 Mock 不加载开发机的本地索引。
    if not finder.url and local:
        models, python = configured_models(project)
        index = models.index(demo=demo)
        if index.with_suffix(".json").is_file():
            return local_finder(index, python)
    return finder
