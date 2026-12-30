"""本地候选目录与审核队列分离。只按原件摘要读取缓存。"""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageChops, ImageOps

from scripts.naiwahub import Candidate
from scripts.public_web import MIB, public_url

DB = "crawl.sqlite3"


class Cached(Candidate):
    """原件来自本地缓存，绝不按页面传入的网址下载。"""


def open_store(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS links (
            url TEXT PRIMARY KEY, page TEXT, title TEXT, credit TEXT, source TEXT,
            status TEXT DEFAULT '待抓取', checked INTEGER DEFAULT 0, reason TEXT DEFAULT '',
            digest TEXT, width INTEGER, height INTEGER, format TEXT);
        CREATE TABLE IF NOT EXISTS pictures (
            digest TEXT PRIMARY KEY, image BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS vision_scores (
            url TEXT PRIMARY KEY, digest TEXT NOT NULL, score REAL NOT NULL, threshold REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS signatures (
            digest TEXT PRIMARY KEY, width INTEGER, height INTEGER, pixels BLOB);
        CREATE TABLE IF NOT EXISTS unreadable (
            digest TEXT PRIMARY KEY, reason TEXT);
        CREATE TABLE IF NOT EXISTS failures (
            at INTEGER, source TEXT, reason TEXT);
        CREATE TABLE IF NOT EXISTS pages (
            scope TEXT, url TEXT, checked INTEGER DEFAULT 0, reason TEXT DEFAULT '',
            PRIMARY KEY(scope,url));
        CREATE TABLE IF NOT EXISTS matches (
            digest TEXT PRIMARY KEY, existing TEXT);
        CREATE TABLE IF NOT EXISTS dismissed (
            digest TEXT PRIMARY KEY, existing TEXT);
        CREATE TABLE IF NOT EXISTS repositories (
            name TEXT PRIMARY KEY, pushed TEXT, checked INTEGER);
        CREATE TABLE IF NOT EXISTS cursors (
            source TEXT PRIMARY KEY, next_page INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS pauses (
            host TEXT PRIMARY KEY, resume_at INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS by_page ON links(page);
    """)
    return db


def registration(source, link):
    url = str(public_url(link.url))
    page = str(public_url(link.page))
    title = " ".join(link.title.split())[:40] or "奶蛙"
    return url, page, title, link.credit[:200], source


def register_many(db, batch):
    with db:
        db.executemany("""INSERT OR IGNORE INTO links(url,page,title,credit,source)
                          VALUES(?,?,?,?,?)""", batch)
    batch.clear()


def finish(db, url, status, reason="", digest=None, size=(0, 0), fmt=None):
    db.execute("""UPDATE links SET status=?,checked=?,reason=?,digest=?,width=?,height=?,format=?
                  WHERE url=?""", (status, int(time.time()), reason, digest, *size, fmt, url))


def site(url):
    if not isinstance(url, str):
        return ""
    try:
        return (urlsplit(url).hostname or "").rstrip(".").removeprefix("www.")
    except ValueError:
        return ""


def queued(db, limit, min_edge, excluded=frozenset(), *, vision=False, retry_vision=False, retry_duplicates=False):
    # 新发现优先，每个来源轮流取一张。降低尺寸门槛后重试之前跳过的图片。
    db.create_function("new_site", 2, lambda url, page: site(page) not in excluded and site(url) not in excluded)
    return db.execute("""
        SELECT *, row_number() OVER (PARTITION BY source ORDER BY checked, rowid) AS turn
        FROM links WHERE CASE
          WHEN :retry THEN :vision AND status IN ('视觉隔离','识别失败') AND min(width,height)>=:edge
          WHEN :duplicates THEN status='重复' AND checked>0 AND digest IS NULL
          ELSE status='待抓取' OR (status='尺寸不足' AND min(width,height)>=:edge)
            OR (checked < :cutoff AND (status='失败' OR (:vision AND status='识别失败')))
        END AND (:all_sites OR new_site(url,page))
        ORDER BY turn,checked,rowid LIMIT :budget
    """, dict(vision=vision, retry=retry_vision, duplicates=retry_duplicates,
              edge=min_edge, cutoff=int(time.time()) - 3600,
              all_sites=not excluded, budget=limit)).fetchall()


def signature(image):
    with image.convert("RGBA") as rgba:
        # 在白色背景上合成，保留透明度作为独立通道，避免透明与不透明素材混淆。
        with rgba.resize((32, 32), Image.Resampling.LANCZOS) as small:
            canvas = Image.new("RGB", small.size, "white")
            canvas.paste(small, mask=small.getchannel("A"))
            canvas.putalpha(small.getchannel("A"))
            return canvas.tobytes()


def sample(raw):
    with Image.open(BytesIO(raw), formats=["JPEG", "PNG"]) as image:
        if image.width * image.height > 25_000_000:
            raise ValueError("原图尺寸超限")
        with ImageOps.exif_transpose(image) as still:
            return *still.size, signature(still)


def hash_bits(pixels):
    small = Image.frombytes("RGBA", (32, 32), pixels).convert("L").resize((9, 8)).tobytes()
    return sum((small[i] > small[i + 1]) << i for i in range(71) if i % 9 != 8)


class Similar:
    """先粗筛明暗变化，再限制全图误差和局部峰值，避免把换字或换色判成重复。"""
    def __init__(self):
        self.refs: dict[str, tuple[int, int, int, bytes]] = {}

    def add(self, digest, width, height, pixels):
        self.refs[digest] = (width, height, hash_bits(pixels), pixels)

    def size(self, digest):
        return self.refs[digest][:2]

    def larger(self, digest, width, height):
        w, h = self.size(digest)
        return width > w and height > h

    def match(self, width, height, pixels):
        image = Image.frombytes("RGBA", (32, 32), pixels)
        best = None
        largest = 0
        for variant in (image, ImageOps.mirror(image)):
            bits = hash_bits(variant.tobytes())
            for digest, (w, h, key, data) in self.refs.items():
                if w * h <= largest:
                    continue
                if abs(w * height - width * h) > .015 * width * h or (key ^ bits).bit_count() > 8:
                    continue
                diff = ImageChops.difference(variant, Image.frombytes("RGBA", (32, 32), data))
                delta = diff.tobytes()
                # 重采样和轻水印可能留下极少数峰值，仅在全图平均误差很低时容忍。
                peak, total = max(delta), sum(delta)
                if (peak <= 25 and total <= 4096 * 3) or (peak <= 32 and total <= 4096):
                    # 同时有缩略图和原图时，按较大的一张判断是否还值得保留。
                    best, largest = digest, w * h
        return best

    def index(self, db, files, progress=lambda: None):
        cached = {r["digest"]: r for r in db.execute("SELECT * FROM signatures")}
        skipped = {r[0] for r in db.execute("SELECT digest FROM unreadable")}
        pending: list[tuple[str, int, int, bytes]] = []

        def flush():
            with db:
                db.executemany("INSERT OR IGNORE INTO signatures VALUES(?,?,?,?)", pending)
            pending.clear()

        for digest, path in files.items():
            progress()
            if digest in skipped:
                continue
            if digest in cached:
                r = cached[digest]
                self.add(digest, r["width"], r["height"], r["pixels"])
                continue
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("比对期间文件发生变化，请重试")
            try:
                w, h, pixels = sample(raw)
            except (ValueError, OSError, SyntaxError, Image.DecompressionBombError,
                    Image.DecompressionBombWarning) as exc:
                # 旧图无法解码时保留摘要判重，也不妨碍其他图片采集。
                with db:
                    db.execute("INSERT OR IGNORE INTO unreadable VALUES(?,?)", (digest, type(exc).__name__))
                continue
            pending.append((digest, w, h, pixels))
            if len(pending) >= 64:
                flush()
            self.add(digest, w, h, pixels)
        flush()


def dismissed(folder, known):
    if not known or not (folder / DB).is_file():
        return set()
    try:
        with closing(open_store(folder)) as db:
            return {digest for digest, ref in db.execute("SELECT * FROM dismissed") if ref in known}
    except (OSError, sqlite3.Error):
        # 本地缓存故障由跨站图源报告，其他图源仍可预览。
        return set()


def candidates(folder, search, known):
    if not (folder / DB).is_file() or search.mood or search.tag or search.series not in ("", "奶蛙", "naiwa"):
        return
    with closing(open_store(folder)) as db:
        # 旧版缓存可能曾把更大的图片自动标为重复，让它重新参与选择。
        matched = {digest for digest, ref in db.execute("""
            SELECT m.digest, m.existing FROM matches m
            JOIN signatures a ON a.digest=m.digest JOIN signatures b ON b.digest=m.existing
            WHERE a.width<=b.width OR a.height<=b.height
        """) if ref in known}
        rows = db.execute("""SELECT l.*, length(p.image) AS size FROM links l
                              JOIN pictures p ON p.digest=l.digest
                              WHERE status='候选' ORDER BY l.rowid""")
        for r in rows:
            if r["digest"] in matched:
                continue
            text = f"奶蛙 Naiwa {r['title']} {r['credit']} {r['source']} {public_url(r['page']).host}"
            if not all(word in text.casefold() for word in search.query.casefold().split()):
                continue
            asset = dict(sha256=r["digest"], bytes=r["size"], width=r["width"], height=r["height"],
                         format=r["format"], frames=1, rightsUnknown=True, credit=r["credit"],
                         source=r["source"], collected=r["checked"])
            yield Cached(r["url"], r["page"], r["title"], asset)


def read_picture(folder, item):
    digest = item.asset["sha256"]
    if not re.fullmatch("[0-9a-f]{64}", digest) or not (folder / DB).is_file():
        raise ValueError("跨站候选已失效")
    with closing(sqlite3.connect(folder / DB)) as db:
        row = db.execute("SELECT image FROM pictures WHERE digest=? AND length(image)<=?",
                         (digest, 25 * MIB)).fetchone()
    if not row:
        raise ValueError("跨站原件已失效，请重新采集")
    return row[0]


def report(db):
    totals = db.execute("SELECT source,status,count(*) FROM links GROUP BY source,status ORDER BY source,status")
    grouped: dict[str, dict[str, int]] = {}
    for source, status, count in totals:
        grouped.setdefault(source, {})[status] = count
    return json.dumps(grouped, ensure_ascii=False)
