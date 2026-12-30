"""管理端只能启动内置来源。自定义入口和外部搜索密钥留在本机命令行。"""
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Event, Lock, Thread

from fastapi import HTTPException

from scripts import crawl_store


class Stopped(Exception):
    pass


class Jobs:
    def __init__(self, root: Path, inbox: Path):
        self.root = root
        self.inbox = inbox
        self.lock = Lock()
        self.cancel = Event()
        self.running = False
        self.message = ""

    def status(self):
        with self.lock:
            result = dict(running=self.running, message=self.message, ready=0, pending=0, failed=0,
                          duplicate=0, small=0, unsupported=0, issue="")
        path = self.root / "crawl" / crawl_store.DB
        if path.is_file():
            try:
                with closing(sqlite3.connect(path, timeout=1)) as db:
                    totals = dict(db.execute("SELECT status,count(*) FROM links GROUP BY status"))
                    last = db.execute("""SELECT source,reason FROM links WHERE status='失败'
                                         ORDER BY checked DESC LIMIT 1""").fetchone()
                    result.update(ready=totals.get("候选", 0), pending=totals.get("待抓取", 0),
                                  failed=totals.get("失败", 0), duplicate=totals.get("重复", 0),
                                  small=totals.get("尺寸不足", 0), unsupported=totals.get("不支持", 0),
                                  issue=" ".join(last) if last else "")
            except sqlite3.Error:
                result["message"] = "暂时无法读取采集进度"
        return result

    def start(self, new_sites: bool = False):
        with self.lock:
            if self.running:
                raise HTTPException(409, "正在采集，请等本轮结束")
            self.running = True
            self.message = "正在发现公开图源"
            self.cancel.clear()
            Thread(target=self._run, args=(new_sites,), daemon=True).start()
        return self.status()

    def stop(self):
        with self.lock:
            if self.running:
                self.cancel.set()
                self.message = "正在停止"
        return self.status()

    def update(self, message=""):
        if self.cancel.is_set():
            raise Stopped
        if message:
            with self.lock:
                self.message = message

    def _run(self, new_sites=False):
        from scripts import crawl_web
        message = "本轮结束，预览列表后可选择图片"
        try:
            options = ["--storage", str(self.root), "--inbox", str(self.inbox)]
            if new_sites:
                options.append("--new-sites")
                message = "新站采集结束，预览列表仍显示全部缓存"
            args = crawl_web.parse_args(options)
            failures = crawl_web.run(args, self.update)
            if failures:
                message = "部分图源不可用，已保留其他结果。 " + "，".join(failures)
        except Stopped:
            message = "已停止，已采集的候选保留"
        except Exception as exc:
            message = "采集未完成，请查看本机日志。" + crawl_web.reason(exc)
        finally:
            with self.lock:
                self.running = False
                self.message = message
