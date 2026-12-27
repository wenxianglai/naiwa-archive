"""管理端只从奶蛙 Hub 的公开索引选取原件。"""
import json
import re
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

from scripts import naiwahub
from scripts.download_images import Fetcher
from scripts.naiwahub import Candidate


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str
    limit: int


class Download(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str


@dataclass
class Search:
    source: str = ""
    query: str = ""
    series: str = ""
    mood: str = ""
    tag: str = ""
    formats = ("jpg", "png")


def _search(source: str) -> Search:
    value = source.strip()
    if len(value) > 2048:
        raise HTTPException(422, "链接或关键词过长")
    if value.startswith(f"https://{naiwahub.HUB}/"):
        return Search(source=value)
    if not value or re.search(r"[/\\:]|\.html?$", value, re.I):
        raise HTTPException(422, "请输入奶蛙 Hub 公开页面的 HTTPS 链接或关键词")
    name, sep, term = value.partition("=")
    field = {"系列": "series", "心情": "mood", "标签": "tag"}.get(name)
    if field and sep:
        if not term.strip():
            raise HTTPException(422, f"请填写{name}名称")
        return Search(**{field: term.strip()})
    return Search(query=value)


class Downloads:
    def __init__(self):
        self.pending: OrderedDict[str, Candidate] = OrderedDict()
        self.lock = Lock()
        self.next_request = 0.0

    @contextmanager
    def _network(self):
        # 多个窗口共享请求间隔。这里只锁下载器，审核和上传不必等待网络。
        with self.lock, httpx.Client(timeout=40, headers={"User-Agent": "NaiwaArchiveDownloader/1.0"}) as client:
            fetch = Fetcher(client, {naiwahub.HUB, httpx.URL(naiwahub.INDEX).host}, 1.0)
            fetch.next_request = self.next_request
            try:
                yield fetch
            except httpx.HTTPStatusError as exc:
                raise HTTPException(502, f"来源站返回 {exc.response.status_code}，请稍后重试") from exc
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                raise HTTPException(502, "无法访问奶蛙 Hub 或原件仓库，请检查网络") from exc
            except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
                raise HTTPException(502, "无法读取奶蛙 Hub 的原件索引") from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            finally:
                self.next_request = fetch.next_request

    def preview(self, request: Preview, known: set[str]):
        if not 1 <= request.limit <= 100:
            raise HTTPException(422, "预览数量应为 1 到 100")
        search = _search(request.source)
        items = []
        with self._network() as fetch:
            for item in naiwahub.select(fetch, search):
                asset = item.asset
                digest = asset["sha256"]
                if asset["frames"] != 1 or digest in known:
                    continue
                size = asset["bytes"]
                if (type(size) is not int or not 0 < size <= 25 * 1024**2
                        or not re.fullmatch("[a-f0-9]{64}", digest)
                        or not isinstance(item.title, str) or len(json.dumps(asset)) > 65536):
                    raise HTTPException(502, "原件索引中的大小、校验值或标题异常")
                token = token_urlsafe()
                known.add(digest)
                self.pending[token] = item
                if len(self.pending) > 500:
                    self.pending.popitem(last=False)
                items.append({"token": token, "title": item.title, "bytes": size})
                if len(items) == request.limit:
                    break
        return {"items": items}

    def download(self, token: str) -> tuple[Candidate, bytes, str]:
        with self._network() as fetch:
            item = self.pending.get(token)
            if item is None:
                raise HTTPException(409, "预览已失效，请重新预览")
            raw = fetch.get(item.url)
            return item, raw, item.verified_digest(raw)


def source_folder(inbox: Path) -> Path:
    folder = inbox / ".sources"
    try:
        resolved = folder.resolve()
    except RuntimeError as exc:
        raise OSError("无法读取来源目录") from exc
    if resolved != inbox.resolve() / ".sources":
        raise OSError("来源目录指向其他位置")
    return folder


def source_titles(inbox: Path) -> dict[str, str]:
    titles: dict[str, str] = {}
    try:
        folder = source_folder(inbox)
        files = list(folder.glob("*.json"))
    except OSError:
        return titles
    for path in files:
        try:
            if path.is_symlink() or not path.is_file() or not re.fullmatch("[a-f0-9]{64}", path.stem):
                continue
            record = json.loads(path.read_text(encoding="utf-8"))
            title = record["title"]
            if record["sha256"] == path.stem and isinstance(title, str) and title.strip():
                titles[path.stem] = title
        except (OSError, KeyError, TypeError, ValueError):
            continue
    return titles
