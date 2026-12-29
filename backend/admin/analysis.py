"""按需启动审核模型。管理端只存建议，不改变任何图片的审核状态。"""
import json
import logging
import os
from hashlib import sha256
from pathlib import Path
from stat import S_ISREG
import subprocess
from threading import Condition, Thread, Timer
from time import monotonic

from admin.opinions import Opinion, current_review_version
from admin.review_head import ReviewHead
from app.database import PROJECT, setting
from app.light_models import light_python
from scripts.ask_model import LIGHT_MODELS, MODELS, light_version
from scripts.naiwa_vision import Classifier, load_filter

SCRIPT = PROJECT / "backend/scripts/ask_model.py"
UNAVAILABLE = {"status": "unavailable", "message": "模型暂不可用，可以手动审核"}
log = logging.getLogger("uvicorn.error")


class Analyzer:
    def __init__(self, root: Path, inbox: Path):
        self.root = root.resolve()
        self.inbox = inbox.resolve()
        light = setting("NAIWA_LIGHT_MODELS")
        models = light or setting("NAIWA_YOLO_MODELS", str(PROJECT.parent / "naiwa-yolo-model"))
        self.models = (PROJECT / Path(models).expanduser()).resolve()
        self.light_models = self.models if light else None
        self.vision: Classifier | None = None
        self.vision_failed = False
        self.review_head: ReviewHead | None = None
        self.review_version = ""
        self.python = setting("NAIWA_REVIEW_PYTHON") or (light_python(self.models) if light else "")
        self.condition = Condition()
        self.worker: Thread | None = None
        self.process: subprocess.Popen[str] | None = None
        self.active = ""
        self.queue: dict[str, Path] = {}
        self.results: dict[str, tuple[float, dict]] = {}
        self.closed = False

    def request(self, digest: str, path: Path, *, background: bool = False) -> dict:
        required = LIGHT_MODELS if self.light_models else MODELS
        if not all((self.models / "model" / name).is_file() for name in required):
            return UNAVAILABLE
        with self.condition:
            if self.closed:
                return UNAVAILABLE
            cached = self.results.get(digest)
            if cached and cached[0] > monotonic():
                result = cached[1]
                if result["status"] != "ready":
                    return result
                try:
                    if result["row"].get("review_version") == current_review_version(self.root, self.light_models):
                        return result
                except OSError:
                    self.results.pop(digest)
                    return UNAVAILABLE
                self.results.pop(digest)
            if background and (self.active or self.queue):
                return {"status": "pending"}
            if digest != self.active and digest not in self.queue:
                # 快速切图时不积压整条审核队列，仍在查看的页面会重新请求。
                if len(self.queue) >= 4:
                    del self.queue[next(iter(self.queue))]
                self.queue[digest] = path.absolute()
            if self.worker is None:
                self.worker = Thread(target=self._run, daemon=True)
                self.worker.start()
            self.condition.notify()
            return {"status": "pending"}

    def _start(self):
        command = ([self.python, "-X", "utf8", str(SCRIPT)] if self.python
                   else ["uv", "run", "backend/scripts/ask_model.py"])
        if self.light_models:
            command.append("--light")
        env = {**os.environ, "PYTHONUTF8": "1", "YOLO_OFFLINE": "true", "HF_HUB_OFFLINE": "1"}
        env.setdefault("OMP_NUM_THREADS", "3")
        env.setdefault("MKL_NUM_THREADS", "3")
        for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            env.pop(key, None)
        return subprocess.Popen(
            [*command, "--serve", "--models", str(self.models),
             "--library", str(self.root), "--inbox", str(self.inbox)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8", cwd=PROJECT, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def _stop(self):
        if self.process is not None:
            child, self.process = self.process, None
            with child:
                if child.stdin:
                    child.stdin.close()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()

    def _cross_check(self, answer: dict, path: Path) -> bool:
        """优先使用校准过的联合模型。未安装时沿用爬虫模型的交叉判断。"""
        answer.pop("review_version", None)
        try:
            version = current_review_version(self.root)
            if version is None:
                self._check_crawler(answer, path)
                return True
            if self.review_head is None or self.review_version != version:
                head = ReviewHead(self.root / "crawl")
                if current_review_version(self.root) != version:
                    raise ValueError("推理期间模型配置已改变")
                self.review_head, self.review_version = head, version
            if not S_ISREG(path.lstat().st_mode):
                raise ValueError("审核图片必须是普通文件")
            raw = path.read_bytes()
            if sha256(raw).hexdigest() != answer["digest"]:
                raise ValueError("推理期间图片已改变")
            decision, score = self.review_head.classify(raw, answer["score"], answer["model"])
            if current_review_version(self.root) != version:
                raise ValueError("推理期间模型配置已改变")
        except (OSError, ValueError, KeyError, TypeError):
            answer["review_answer"] = answer["answer"]
            answer["answer"] = "unsure"
            log.warning("联合模型无法核验当前图片，保留待审", exc_info=True)
            return False
        answer["review_answer"] = answer["answer"]
        # 分类头只学过奶蛙和奶龙，不能凭它把无关图片判为奶蛙。
        if decision == "yes" and answer["review_answer"] == "no":
            decision = "unsure"
        answer.update(answer=decision, review_score=score, review_version=version)
        return True

    def _check_crawler(self, answer: dict, path: Path) -> None:
        model = self.root / "crawl/naiwa-vision.json"
        if self.vision_failed or not model.is_file() or not S_ISREG(path.lstat().st_mode):
            return
        if self.vision is None:
            try:
                self.vision = load_filter(model)
            except ValueError:
                self.vision_failed = True
                log.warning("爬虫视觉模型无法加载，本次只使用审核模型", exc_info=True)
                return
        try:
            score = self.vision(path.read_bytes())
        except Exception:
            log.warning("爬虫视觉模型无法判断当前图片", exc_info=True)
            return
        answer["vision_score"] = score
        answer["vision_threshold"] = self.vision.threshold
        if answer["answer"] in ("yes", "no") and (answer["answer"] == "yes") != (score >= self.vision.threshold):
            answer["review_answer"] = answer["answer"]
            answer["answer"] = "unsure"

    def _ask(self, digest: str, path: Path) -> dict:
        if self.light_models:
            version = light_version(self.light_models)
            if self.review_version != version:
                self._stop()
                self.review_version = version
        if not self.process or self.process.poll() is not None:
            self._stop()
            self.process = self._start()
        child = self.process
        assert child.stdin and child.stdout
        timeout = Timer(240, child.kill)
        timeout.daemon = True
        timeout.start()
        try:
            print(json.dumps(dict(digest=digest, path=str(path))), file=child.stdin, flush=True)
            answer = json.loads(child.stdout.readline(65536))
        finally:
            timeout.cancel()
        if not isinstance(answer, dict) or answer.get("digest") != digest or not answer.get("model"):
            raise ValueError("审核模型未返回当前图片的意见")
        opinion = Opinion.model_validate(answer)
        if self.light_models:
            # 联合分类头只在完整模型的分数上训练过。
            if answer["model"] != self.review_version or self.review_version != light_version(self.light_models):
                raise ValueError("推理期间轻量模型已改变")
            answer["review_version"] = self.review_version
        elif not self._cross_check(answer, path):
            return UNAVAILABLE
        opinion.answer = answer["answer"]
        return dict(status="ready", model=opinion.model_dump(include={"answer", "tag", "series"}),
                    indexing=bool(answer.get("indexing")), row=answer)

    def _run(self):
        while True:
            with self.condition:
                if not self.condition.wait_for(lambda: self.closed or self.queue, timeout=180) or self.closed:
                    self._stop()
                    self.vision = None
                    self.review_head = None
                    self.vision_failed = False
                    self.worker = None
                    return
                digest, path = self.queue.popitem()
                self.active = digest
            try:
                result = self._ask(digest, path)
            except Exception:
                log.warning("审核模型未能完成识别，请检查本机模型文件与运行环境", exc_info=True)
                self._stop()
                result = UNAVAILABLE
            with self.condition:
                self.active = ""
                self.results.pop(digest, None)
                if len(self.results) >= 64:
                    del self.results[next(iter(self.results))]
                # 首次扫描仍在补相似特征，下次轮询重新比对。
                self.results[digest] = (monotonic() + 10, result)

    def close(self):
        with self.condition:
            self.closed = True
            self.queue.clear()
            self.condition.notify()
            worker = self.worker
        if worker:
            worker.join(timeout=4)
            if worker.is_alive() and self.process:
                self.process.kill()
