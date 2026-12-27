"""Collect pictures in a local inbox, separate from the live archive."""
import argparse
import hashlib
import json
import sys
import time
import warnings
from io import BytesIO
from itertools import islice
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from PIL import Image

from app.database import PROJECT, storage_root
from app.services.ingest import decode
from scripts import naiwahub
from scripts.naiwahub import Candidate


class Gallery(HTMLParser):
    """Prefer linked files over inline previews. Never follow arbitrary navigation."""

    def __init__(self, url: str):
        super().__init__()
        self.base = url
        self.downloads: list[str] = []
        self.images: list[str] = []
        self.next_page: str | None = None

    def handle_starttag(self, tag, attrs):
        a = {key: value or "" for key, value in attrs}
        href = a.get("href", "").strip()
        if tag == "base" and href:
            self.base = urljoin(self.base, href)
        if tag in {"a", "link"} and href and "next" in a.get("rel", "").lower().split():
            self.next_page = urljoin(self.base, href)
        elif tag == "a" and href and not href.startswith("#"):
            if "download" in a or urlsplit(href).path.lower().endswith((".jpg", ".jpeg", ".png")):
                self.downloads.append(urljoin(self.base, href))
        elif tag == "img":
            for attr in ("data-original", "data-src", "src"):
                src = a.get(attr, "").strip()
                if src and not src.startswith("data:"):
                    self.images.append(urljoin(self.base, src))
                    break


class Fetcher:
    def __init__(self, client, hosts, delay):
        self.client = client
        self.hosts = hosts
        self.delay = delay
        self.next_request = 0.0
        self.extra_url: str | None = None

    def check(self, url):
        parsed = httpx.URL(url)
        if (parsed.scheme not in {"http", "https"} or not parsed.host or parsed.userinfo
                or parsed.host not in self.hosts or parsed.port is not None):
            if naiwahub.HUB in self.hosts:
                raise ValueError("只允许奶蛙 Hub 的公开页面和原件仓库")
            raise ValueError(f"未允许的网址或端口 {parsed.host}，如需使用图片域名请指定 --allow-host")
        if naiwahub.HUB in self.hosts:
            if url == self.extra_url and parsed.scheme == "https":
                return parsed
            if parsed.scheme != "https" or (parsed.host != naiwahub.HUB and not str(parsed).startswith(naiwahub.BASE)):
                raise ValueError("只允许奶蛙 Hub 的公开页面和原件仓库")
            if parsed.host == naiwahub.HUB and parsed.path.startswith(("/api/", "/dev/", "/review", "/_admin")):
                raise ValueError("跳过站点限制抓取的路径")
        return parsed

    def get(self, url, *, page=False, limit_mb=25):
        limit = (5 if page else limit_mb) * 1024 * 1024
        for _ in range(6):
            target = self.check(url)
            time.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + self.delay
            with self.client.stream("GET", target) as response:
                if response.is_redirect and response.headers.get("location"):
                    url = str(target.join(response.headers["location"]))
                    continue
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    if len(data) + len(chunk) > limit:
                        raise ValueError(f"文件超过 {limit // 1024**2} MiB")
                    data.extend(chunk)
                if page:
                    return str(target), data.decode(response.encoding or "utf-8", errors="replace")
                return bytes(data)
        raise ValueError("重定向次数过多")


def discover(fetch, start, pages, inline):
    visited = set()
    seen = set()
    url = start
    for _ in range(pages):
        if not url or urldefrag(url).url in visited:
            break
        url, html = fetch.get(url, page=True)
        visited.add(urldefrag(url).url)
        gallery = Gallery(url)
        gallery.feed(html)
        gallery.close()
        links = gallery.images if inline else gallery.downloads
        for link in links:
            link = urldefrag(link).url
            if link and link not in seen and urlsplit(link).scheme in {"http", "https"}:
                seen.add(link)
                yield Candidate(link, url, link)
        url = gallery.next_page


def inspect_image(raw, asset):
    if asset and asset["format"] in ("webp", "gif", "png"):
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw), formats=[asset["format"].upper()]) as image:
                if image.format != "PNG" or getattr(image, "is_animated", False):
                    image.load()
                    return "extras", asset["format"], image.size
    ext, decoded = decode(raw)
    with decoded:
        return "images", ext, decoded.size


class Inbox:
    def __init__(self, root: Path):
        self.root = root
        self.log = root / "sources.jsonl"
        self.saved = {}
        if self.log.exists():
            with self.log.open(encoding="utf-8") as rows:
                for row in rows:
                    record = json.loads(row)
                    self.saved[record["url"]] = record

    def contains(self, item):
        record = self.saved.get(item.url)
        if not record or (item.asset and item.asset["sha256"] != record["sha256"]):
            return False
        path = self.root / record["folder"] / record["file"]
        return (path.is_file() and not path.is_symlink()
                and hashlib.sha256(path.read_bytes()).hexdigest() == record["sha256"])

    def save(self, item, raw):
        digest = item.verified_digest(raw)
        asset = item.asset
        folder, ext, (width, height) = inspect_image(raw, asset)
        path = self.root / folder / f"{digest}.{ext}"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.is_symlink() or path.read_bytes() != raw:
                raise ValueError("同名文件内容异常，请检查待选目录")
            status = "重复"
        else:
            with NamedTemporaryFile(dir=path.parent, prefix=".part-", delete=False) as tmp:
                temp = Path(tmp.name)
                try:
                    tmp.write(raw)
                    tmp.close()
                    path.hardlink_to(temp)
                finally:
                    temp.unlink(missing_ok=True)
            status = "已保存"
        record = dict(page=item.page, url=item.url, title=item.title, folder=folder,
                      file=path.name, width=width, height=height, sha256=digest)
        if asset:
            for field in ("stableID", "sourceURLs", "creator", "rights", "rightsUnknown", "tags", "series"):
                record[field] = asset.get(field)
        with self.log.open("a", encoding="utf-8") as stream:
            print(json.dumps(record, ensure_ascii=False), file=stream)
        self.saved[item.url] = record
        return status


def run(args, client):
    if args.gallery:
        hosts = {httpx.URL(args.gallery).host, *args.allow_host}
        if naiwahub.HUB in hosts:
            raise ValueError("奶蛙 Hub 请直接传入网址，不加 --gallery")
        fetch = Fetcher(client, hosts, 1.0)
        stream = discover(fetch, args.gallery, args.pages, args.inline)
    else:
        fetch = Fetcher(client, {naiwahub.HUB, httpx.URL(naiwahub.INDEX).host}, 1.0)
        stream = naiwahub.select(fetch, args, allow_local=True)
    items = list(islice(stream, args.limit))
    if not items:
        print("没有符合条件的图片。可检查格式、关键词、分类和索引覆盖范围。")
        return 0
    for i, item in enumerate(items, 1):
        label = f'{item.asset["format"].upper()} · {item.asset["stableID"]}' if item.asset else ""
        print(f"{i:>4}  {item.title}  {label}")
    size = sum(x.asset["bytes"] for x in items if x.asset)
    print(f"候选 {len(items)} 项" + (f"，共 {size / 1024**2:.1f} MiB（含已下载项）" if size else ""))
    if args.interactive:
        args.download = input("开始下载？输入 y 确认，回车取消。 ").strip().lower() == "y"
    if not args.download:
        print("仅预览，未下载图片。命令行加 --download 即可保存。")
        return 0
    root = args.output.expanduser().resolve()
    live = storage_root()
    if any(path.resolve().is_relative_to(live) or path.is_symlink()
           for path in (root, root / "images", root / "extras", root / "sources.jsonl")):
        raise ValueError("请使用独立于正式图库的普通目录")
    inbox = Inbox(root)
    stats: Counter[str] = Counter()
    for i, item in enumerate(items, 1):
        try:
            status = "已有" if inbox.contains(item) else inbox.save(item, fetch.get(item.url))
        except (OSError, ValueError, SyntaxError, httpx.HTTPError, httpx.InvalidURL,
                Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            stats["失败"] += 1
            print(f"[{i}/{len(items)}] 失败 {item.title} {exc}", file=sys.stderr)
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403, 429):
                print("站点限制访问，已停止。", file=sys.stderr)
                break
        else:
            stats[status] += 1
            print(f"[{i}/{len(items)}] {status} {item.title}", flush=True)
    print(dict(stats), root)
    return 1 if stats["失败"] else 0


def parse_args(argv):
    parser = argparse.ArgumentParser(description="批量下载图片到待选目录，默认只预览。")
    parser.add_argument("source", nargs="?", help="奶蛙 Hub 分类、搜索结果、详情页网址或已保存的 HTML 文件")
    parser.add_argument("--query", default="", help="在公开索引中搜索标题、描述、标签等，空格分词")
    parser.add_argument("--series", help="角色系列，如 奶蛙")
    parser.add_argument("--mood", help="心情，如 开心")
    parser.add_argument("--tag", help="标签，如 经典表情")
    parser.add_argument("--formats", nargs="+", choices=naiwahub.FORMATS, help="默认静态 jpg png，详情页自动选原格式")
    parser.add_argument("--gallery", help="其他网站的静态页面网址，默认抓取下载链接和 JPG / PNG 直链")
    parser.add_argument("--pages", type=int, default=1, help="通用模式按 rel=next 翻页的最大页数")
    parser.add_argument("--inline", action="store_true", help="通用模式只取 img 标签，可能包含缩略图")
    parser.add_argument("--allow-host", action="append", default=[], help="通用模式额外允许的图片域名，可重复")
    parser.add_argument("--limit", type=int, help="只处理前 N 个候选")
    parser.add_argument("--output", type=Path, default=PROJECT / "storage" / "inbox", help="待选目录")
    parser.add_argument("--download", action="store_true", help="实际下载，跳过已保存且校验通过的文件")
    parser.add_argument("--interactive", action="store_true", help="交互式选择及确认")
    args = parser.parse_args(argv)
    if args.interactive:
        value = input("粘贴奶蛙 Hub 页面链接、已保存的 HTML 路径，或输入关键词、系列=奶蛙、心情=开心、标签=经典表情\n> ").strip().strip("\"'")
        if value.startswith("https://") or value.lower().endswith((".html", ".htm")):
            args.source = value
        elif value.startswith("系列="):
            args.series = value[3:]
        elif value.startswith("心情="):
            args.mood = value[3:]
        elif value.startswith("标签="):
            args.tag = value[3:]
        else:
            args.query = value
        if input("是否包含 GIF、WebP 和动画 PNG？输入 y 包含，回车用默认格式（详情页保留原格式）。 ").strip().lower() == "y":
            args.formats = naiwahub.FORMATS
    if args.pages < 1 or (args.limit is not None and args.limit < 1):
        parser.error("页数和数量必须为正整数")
    filters = (args.query.strip(), args.series, args.tag, args.mood, args.source)
    if args.gallery and any((*filters, args.formats)):
        parser.error("--gallery 不能与奶蛙 Hub 专用筛选条件混用")
    if not args.gallery and not any(filters):
        parser.error("请输入具体页面链接或指定关键词、系列、心情、标签")
    if not args.gallery and (args.inline or args.pages != 1 or args.allow_host):
        parser.error("--inline、--pages 和 --allow-host 仅用于 --gallery")
    return args


def main():
    try:
        args = parse_args(sys.argv[1:])
        with httpx.Client(timeout=40, headers={"User-Agent": "NaiwaArchiveDownloader/1.0"}) as client:
            return run(args, client)
    except KeyboardInterrupt:
        print("已中断，重新执行即可跳过已完成的文件。", file=sys.stderr)
        return 130
    except (EOFError, OSError, ValueError, KeyError, httpx.HTTPError, httpx.InvalidURL) as exc:
        print(f"无法继续：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
