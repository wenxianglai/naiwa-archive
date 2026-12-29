import json
import re
import sqlite3
import warnings
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock
from typing import Literal

import httpx
from fastapi import HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from scripts import crawl_store, naiwahub, wallpapers
from scripts.download_images import Fetcher
from scripts.naiwahub import Candidate


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str
    limit: int
    min_short_edge: int = Field(default=0, ge=0, le=10000)
    include_collections: bool = False
    catalog: Literal["all", "hub", "wallpapers", "web"] = "hub"
    offset: int = Field(default=0, ge=0)


class Download(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str
    decision: Literal["keep", "skip"] | None = None
    existing: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


@dataclass
class Search:
    source: str = ""
    query: str = ""
    series: str = ""
    mood: str = ""
    tag: str = ""
    formats = ("jpg", "png", "webp")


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


def dimensions(item: Candidate) -> tuple[int, int]:
    asset = item.asset or {}
    width, height = asset.get("width"), asset.get("height")
    if type(width) is int and type(height) is int and 0 < width <= 100000 and 0 < height <= 100000:
        return width, height
    return 0, 0


def static_png(raw: bytes) -> bytes:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(BytesIO(raw), formats=["WEBP"]) as image:
            if getattr(image, "is_animated", False) or image.width * image.height > 25_000_000:
                raise ValueError("只支持不超过 2500 万像素的静态 WebP")
            with ImageOps.exif_transpose(image) as still:
                still.info.clear()
                output = BytesIO()
                still.save(output, "PNG")
                if output.tell() > 25 * 1024**2:
                    raise ValueError("转为 PNG 后超过 25 MiB")
                return output.getvalue()


@contextmanager
def _source_errors():
    try:
        yield
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"来源站返回 {exc.response.status_code}，请稍后重试") from exc
    except OSError as exc:
        raise HTTPException(503, "暂时无法读取本地图片或索引") from exc
    except sqlite3.Error as exc:
        raise HTTPException(503, "暂时无法读取跨站候选，请稍后重试") from exc
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise HTTPException(502, "无法访问奶蛙 Hub 或原件仓库，请检查网络") from exc
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise HTTPException(502, "无法读取图源的原件索引") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _ranked(items, expand, known, min_short_edge):
    direct = Search(query="奶龙")
    candidates = []
    for item in items:
        asset = item.asset
        if isinstance(item, crawl_store.Cached) and expand:
            continue
        digest = asset["sha256"]
        if asset["frames"] != 1 or digest in known:
            continue
        related = expand and not naiwahub.matches(asset, direct)
        if related and not asset["stableID"].startswith(("gh-nailong-memes-", "ghn-nailongnaiwa-")):
            continue
        width, height = dimensions(item)
        if min(width, height) < min_short_edge:
            continue
        size = asset["bytes"]
        if (type(size) is not int or not 0 < size <= 25 * 1024**2
                or not re.fullmatch("[a-f0-9]{64}", digest)
                or not isinstance(item.title, str) or len(json.dumps(asset)) > 65536):
            raise HTTPException(502, "原件索引中的大小、校验值或标题异常")
        candidates.append((related, -min(width, height), -width * height, item))
    return candidates


class Downloads:
    def __init__(self, root: Path):
        self.folder = root / "crawl"
        self.pending: OrderedDict[str, Candidate] = OrderedDict()
        self.lock = Lock()
        self.next_request = 0.0

    @contextmanager
    def _network(self):
        with self.lock, httpx.Client(timeout=40, headers={"User-Agent": "NaiwaArchiveDownloader/1.0"}) as client:
            fetch = Fetcher(client, {naiwahub.HUB, httpx.URL(naiwahub.INDEX).host}, 1.0)
            fetch.next_request = self.next_request
            try:
                yield fetch
            finally:
                self.next_request = fetch.next_request

    def preview(self, request: Preview, known: set[str]):
        if not 1 <= request.limit <= 100:
            raise HTTPException(422, "预览数量应为 1 到 100")
        search = _search(request.source)
        if request.catalog == "web" and search.source:
            raise HTTPException(422, "跨站采集只筛选本地候选，查找页面链接请选择奶蛙 Hub")
        terms = search.query.split()
        expand = request.include_collections and "奶龙" in terms
        if expand:
            search.query = " ".join(term for term in terms if term != "奶龙")
        catalog = "hub" if search.source else request.catalog
        candidates = []
        items: list[dict[str, object]] = []
        failures = []
        with self._network() as fetch:
            sources = {
                "hub": ("奶蛙 Hub", lambda: naiwahub.select(fetch, search)),
                "wallpapers": ("奶蛙壁纸库", lambda: wallpapers.select(search)),
                "web": ("跨站采集", lambda: crawl_store.candidates(self.folder, search, known)),
            }
            for key, (name, select) in sources.items():
                if catalog not in ("all", key):
                    continue
                try:
                    with _source_errors():
                        candidates.extend(_ranked(select(), expand, known, request.min_short_edge))
                except HTTPException:
                    if catalog != "all":
                        raise
                    failures.append(f"“{name}”暂不可用，本次未包含该图源。")
            if len(failures) == len(sources):
                raise HTTPException(502, "所有图源暂不可用，请稍后重试")
            total = 0
            for related, _, _, item in sorted(candidates, key=lambda row: row[:3]):
                digest = item.asset["sha256"]
                if digest in known:
                    continue
                known.add(digest)
                total += 1
                if total <= request.offset or len(items) >= request.limit:
                    continue
                token = token_urlsafe()
                self.pending[token] = item
                if len(self.pending) > 500:
                    self.pending.popitem(last=False)
                width, height = dimensions(item)
                items.append({"token": token, "title": item.title, "bytes": item.asset["bytes"],
                              "width": width, "height": height, "related": related, "page": item.page})
                if isinstance(item, crawl_store.Cached):
                    items[-1].update(web=True, credit=(item.asset or {}).get("credit", ""))
        return {"items": items, "total": total, "warnings": failures}

    def download(self, token: str, *, cached_only=False) -> tuple[Candidate, bytes, str]:
        with self._network() as fetch, _source_errors():
            item = self.pending.get(token)
            if item is None:
                raise HTTPException(409, "预览已失效，请重新预览")
            if isinstance(item, crawl_store.Cached):
                raw = crawl_store.read_picture(self.folder, item)
            elif cached_only:
                raise HTTPException(404, "未找到跨站候选")
            else:
                if item.url.startswith(wallpapers.BASE):
                    fetch.extra_url = item.url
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


def source_records(inbox: Path):
    try:
        folder = source_folder(inbox)
        files = list(folder.glob("*.json"))
    except OSError:
        return
    for path in files:
        try:
            if path.is_symlink() or not path.is_file() or not re.fullmatch("[a-f0-9]{64}", path.stem):
                continue
            record = json.loads(path.read_text(encoding="utf-8"))
            title = record["title"]
            if record["sha256"] == path.stem and isinstance(title, str) and title.strip():
                yield path.stem, record
        except (OSError, KeyError, TypeError, ValueError):
            continue


def source_titles(inbox: Path) -> dict[str, str]:
    return {digest: record["title"].strip() for digest, record in source_records(inbox)}
