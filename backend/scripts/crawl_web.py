"""持续发现奶蛙原图。只生成后台可选的候选，不修改审核结果或发布图片。"""
import argparse
import hashlib
import os
import sqlite3
import sys
import time
import warnings
from collections.abc import Iterable
from contextlib import closing
from io import BytesIO
from pathlib import Path

import httpx
from PIL import Image

from admin.downloads import source_records, static_png
from admin.inbox import _scan, file_digests
from admin.uploads import STATIC_SUFFIXES
from app.database import PROJECT, storage_root
from app.services.ingest import decode
from scripts import crawl_store as store
from scripts import web_sources as sources
from scripts.inbox_files import review_lock
from scripts.public_web import Web, MIB, public_url

ALBUMS = {"memecub": "https://memecub.com/zh/tag/奶蛙",
          "taptap": "https://www.taptap.cn/moment/864216112655502416",
          "leyuan": "https://www.233leyuan.com/post-detail/2105955068442316800",
          "gcores": "https://www.gcores.com/articles/217077",
          "teapawt": "https://www.teapawt.net/Ty_Tuki0609/status/2123271663773221147",
          "bilibili": "https://www.bilibili.com/video/BV14oJC6QEWq/",
          "gengtu": "https://gengtu.net/memes/origin/nai-wa/",
          "memebako": "https://memebako.com/naiwa/wallpapers",
          "naiwa": "https://naiwa.meme/wallpapers/"}
PRESETS = ("steam", *ALBUMS, "directory", "milkyfrog", "verse", "github", "pixiv")
HOMES = {**{k: store.site(v) for k, v in ALBUMS.items()}, "steam": "steamcommunity.com",
         "pixiv": "pixiv.net", "milkyfrog": "milkyfrog.vip", "directory": "nailong.noshower.com",
         "verse": "github.com", "github": "github.com"}
ERRORS = (ValueError, OSError, httpx.HTTPError, httpx.InvalidURL, KeyError, IndexError, TypeError,
          AttributeError, RecursionError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning)


def reason(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if type(exc) is ValueError:
        return str(exc)[:160]
    return type(exc).__name__


def previous_sites(db, inbox):
    # 固定本轮开始前的来源集合，避免同一批的第一张图片阻止后续下载。
    hosts = {store.site(url) for pair in db.execute("SELECT page,url FROM links WHERE checked>0") for url in pair}
    for _, record in source_records(inbox):
        hosts.update(store.site(record.get(key)) for key in ("page", "url"))
    hosts.discard("")
    return hosts


def gallery(db, web, seed, pages, follow_sites=False, excluded=frozenset()):
    seed = str(public_url(seed))
    scope = hashlib.sha256(f"{seed} {follow_sites}".encode()).hexdigest()
    url = seed
    for _ in range(pages):
        try:
            doc = sources.album(web, url)
        except ERRORS as exc:
            if url == seed:
                raise
            with db:
                db.execute("UPDATE pages SET checked=?,reason=? WHERE scope=? AND url=?",
                           (int(time.time()), reason(exc), scope, url))
        else:
            with db:
                db.executemany("INSERT OR IGNORE INTO pages(scope,url) VALUES(?,?)",
                               [(scope, u) for u in sources.next_pages(doc, follow_sites)
                                if u not in (seed, doc.page)])
            yield from doc.links
            with db:
                db.execute("UPDATE pages SET checked=?,reason='' WHERE scope=? AND url=?",
                           (int(time.time()), scope, url))
        rows = db.execute("""SELECT url FROM pages WHERE scope=? AND checked<?
                             ORDER BY checked,rowid""", (scope, int(time.time()) - 86400))
        row = next((r for r in rows if store.site(r[0]) not in excluded), None)
        rows.close()
        if not row:
            break
        url = row[0]


def github(db, web, pages):
    known = {r[0]: (r[1], r[2]) for r in db.execute("SELECT * FROM repositories")}
    found = dict.fromkeys(sources.repositories(web))
    pending = sorted(found, key=lambda r: known.get(r[0], ("", 0))[1])
    remaining = min(10, pages * 2)
    for repo, branch, pushed in pending:
        if repo in known and known[repo][0] == pushed:
            continue
        try:
            yield from sources.repository_images(web, repo, branch)
        except ERRORS as exc:
            with db:
                db.execute("INSERT INTO failures VALUES(?,?,?)", (int(time.time()), repo, reason(exc)))
            pushed = ""
        with db:
            db.execute("INSERT OR REPLACE INTO repositories VALUES(?,?,?)", (repo, pushed, int(time.time())))
        remaining -= 1
        if not remaining or "api.github.com" in web.blocked:
            break


def page_numbers(db, name, count):
    # 每轮刷新首页。只有完整解析一页才前移游标，预算用完或手动停止时留到下轮继续。
    yield 1
    if count < 2:
        return
    row = db.execute("SELECT next_page FROM cursors WHERE source=?", (name,)).fetchone()
    start = row[0] if row else 2
    for page in range(start, start + count - 1):
        yield page
        with db:
            db.execute("INSERT OR REPLACE INTO cursors VALUES(?,?)", (name, page + 1))


def paginated(db, name, web, count):
    pages = page_numbers(db, name, count)
    if name == "steam":
        exhausted = yield from sources.steam(web, pages)
    else:
        known = dict(db.execute("SELECT page,count(*) FROM links WHERE source='pixiv' GROUP BY page"))
        def missing(detail, exc):
            with db:
                db.execute("INSERT INTO failures VALUES(?,?,?)", (int(time.time()), detail, reason(exc)))

        exhausted = yield from sources.pixiv(web, pages, known, missing)
    # 来源在页数上限前已到末页。下一轮从头补查。
    if exhausted:
        with db:
            db.execute("DELETE FROM cursors WHERE source=?", (name,))


def feeds(args, web, db, excluded=frozenset()) -> Iterable[tuple[str, Iterable[sources.Link]]]:
    defaults = () if args.seed or args.query else PRESETS
    for name in args.source or defaults:
        if HOMES[name] in excluded:
            continue
        if name in ("steam", "pixiv"):
            yield name, paginated(db, name, web, args.pages)
        elif name in ALBUMS:
            yield name, gallery(db, web, ALBUMS[name], 1 if name == "memebako" else args.pages, excluded=excluded)
        elif name == "directory":
            yield name, sources.directory(web)
        elif name == "milkyfrog":
            yield name, sources.milkyfrog(web)
        elif name == "verse":
            yield name, sources.verse(web)
        elif name == "github":
            yield name, github(db, web, args.pages)
    for seed in args.seed:
        if store.site(seed) in excluded:
            continue
        name = "相册-" + hashlib.sha256(seed.encode()).hexdigest()[:10]
        yield name, gallery(db, web, seed, args.pages, args.follow_sites, excluded)
    for query in args.query:
        yield "搜索-" + query, sources.brave(web.client, query, os.environ["BRAVE_SEARCH_API_KEY"])


def discover(db, feeds, budget, progress, excluded=frozenset()):
    failures = []
    seen = {r[0] for r in db.execute("SELECT url FROM links")}
    for name, links in feeds:
        progress(f"正在查找 {name}")
        current = added = 0
        batch = []
        try:
            for link in links:
                try:
                    row = store.registration(name, link)
                except (ValueError, httpx.InvalidURL):
                    continue
                current += 1
                if row[0] in seen or store.site(row[0]) in excluded or store.site(row[1]) in excluded:
                    continue
                seen.add(row[0])
                batch.append(row)
                added += 1
                if len(batch) == 64:
                    store.register_many(db, batch)
                    progress()
                if added >= budget:
                    break
            if not current and name != "github" and not (name == "pixiv" and db.execute(
                    "SELECT 1 FROM links WHERE source='pixiv' LIMIT 1").fetchone()):
                raise ValueError("没有识别到原图，检查网页结构或关键词")
        except ERRORS as exc:
            failures.append(name + " " + reason(exc))
            with db:
                db.execute("INSERT INTO failures VALUES(?,?,?)", (int(time.time()), name, reason(exc)))
            print(name, reason(exc), file=sys.stderr, flush=True)
        finally:
            store.register_many(db, batch)
        print(name, "识别", current, "新增链接", added, flush=True)
    return failures


def library(root, inbox):
    files = {d: entry.path for d, entry in _scan(inbox).items() if entry.media_type == "static"}
    originals = (path for path in (root / "original").glob("*")
                 if path.suffix.lower() in STATIC_SUFFIXES and not path.is_symlink() and path.is_file())
    for path, digest in file_digests(originals):
        files.setdefault(digest, path)
    known = set(files)
    urls = {}
    for digest, record in source_records(inbox):
        if digest in files:
            if isinstance(record.get("original_sha256"), str):
                known.add(record["original_sha256"])
            if isinstance(record.get("url"), str):
                urls[record["url"]] = digest
    return files, known, urls


class Unsupported(ValueError):
    """重复请求同一原件不能解决的格式限制。"""


def validated(raw):
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as pic:
            if pic.width * pic.height > 25_000_000:
                raise Unsupported("超过 2500 万像素")
            if getattr(pic, "is_animated", False):
                raise Unsupported("动画")
            fmt = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}[str(pic.format)]
        data = static_png(raw) if fmt == "webp" else raw
        _, image = decode(data)
        with image:
            return fmt, image.size, store.signature(image), hashlib.sha256(data).hexdigest()


def load_vision(args):
    if args.no_vision:
        return None
    model = args.vision_model or args.storage / "crawl" / "naiwa-vision.json"
    try:
        model.lstat()  # 损坏的符号链接也要报错，不能视作未配置。
    except FileNotFoundError:
        if args.vision_model is None and not args.retry_vision:
            return None
        raise ValueError(f"找不到视觉模型 {model}") from None
    try:
        from scripts.naiwa_vision import load_filter
        classifier = load_filter(model)
        if not callable(classifier) or not 0 <= classifier.threshold <= 1:
            raise ValueError("模型或阈值无效")
        return classifier
    except Exception as exc:
        raise ValueError(f"无法加载视觉模型 {model.name}，{reason(exc)}") from exc


def collect_one(db, web, row, known, similar, min_edge, classifier=None):
    url = row["url"]
    referer = row["page"] if (url.startswith("https://i.pximg.net/img-original/")
                              and row["page"].startswith("https://www.pixiv.net/artworks/")) else None
    if httpx.URL(url).host.endswith(".hdslb.com") and row["page"].startswith("https://www.bilibili.com/video/"):
        referer = row["page"]
    _, raw = web.get(url, image=True, referer=referer)
    digest = hashlib.sha256(raw).hexdigest()
    if raw.startswith((b"GIF87a", b"GIF89a")):
        store.finish(db, url, "不支持", "GIF")
        return
    if digest in known or digest in similar.refs:
        store.finish(db, url, "重复", digest, digest)
        return
    try:
        fmt, size, pixels, stored = validated(raw)
    except Unsupported as exc:
        store.finish(db, url, "不支持", str(exc))
        return
    if min(size) < min_edge:
        store.finish(db, url, "尺寸不足", size=size)
        return
    match = stored if stored in known else similar.match(*size, pixels)
    if match and (match == stored or not similar.larger(match, *size)):
        store.finish(db, url, "重复", match, digest, size, fmt)
        return
    if classifier is not None:
        try:
            score = float(classifier(raw))
            if not 0 <= score <= 1:
                raise ValueError("分数超出 0 到 1 的范围")
        except Exception as exc:
            store.finish(db, url, "识别失败", reason(exc), digest, size, fmt)
            return
        threshold = float(classifier.threshold)
        db.execute("INSERT OR REPLACE INTO vision_scores VALUES(?,?,?,?)", (url, digest, score, threshold))
        if score < threshold:
            store.finish(db, url, "视觉隔离", "奶蛙分数低于阈值", digest, size, fmt)
            return
    db.execute("INSERT OR IGNORE INTO pictures VALUES(?,?)", (digest, raw))
    db.execute("INSERT OR REPLACE INTO signatures VALUES(?,?,?,?)", (digest, *size, pixels))
    store.finish(db, url, "候选", digest=digest, size=size, fmt=fmt)
    similar.add(digest, *size, pixels)


def collect(db, web, root, inbox, limit, min_edge, cache_mb, excluded=frozenset(),
            *, classifier=None, retry_vision=False, retry_duplicates=False):
    web.progress("正在比对图库和待审核图片")
    files, known, urls = library(root, inbox)
    # 用户撤销待审图片后，曾与它重复的链接应重新参与采集。
    retained = known | {r[0] for r in db.execute("SELECT digest FROM pictures")}
    missing = [(url,) for url, ref in db.execute("SELECT url,reason FROM links WHERE status='重复'")
               if ref not in retained]
    with db:
        db.executemany("UPDATE links SET status='待抓取', checked=0, reason='' WHERE url=?", missing)
        db.executemany("""UPDATE links SET status='重复',reason=?
                          WHERE url=? AND status IN ('待抓取','失败')""", [(d, u) for u, d in urls.items()])
    rows = store.queued(db, limit, min_edge, excluded, vision=classifier is not None,
                        retry_vision=retry_vision, retry_duplicates=retry_duplicates)
    if not rows:
        return
    similar = store.Similar()
    similar.index(db, files, web.progress)
    for r in db.execute("SELECT s.* FROM signatures s JOIN pictures p ON s.digest=p.digest"):
        similar.add(r["digest"], r["width"], r["height"], r["pixels"])
    used = db.execute("SELECT coalesce(sum(length(image)),0) FROM pictures").fetchone()[0]
    for index, row in enumerate(rows, 1):
        web.progress(f"核对原图 {index}/{len(rows)}")
        if used + 25 * MIB > cache_mb * MIB:
            raise ValueError("候选缓存达到上限，请调整 --cache-mb")
        if httpx.URL(row["url"]).host in web.blocked:
            continue
        try:
            with db:
                collect_one(db, web, row, known, similar, min_edge, classifier)
                used += db.execute("""SELECT coalesce(length(image),0) FROM links
                                   LEFT JOIN pictures ON pictures.digest=links.digest AND links.status='候选'
                                   WHERE url=?""", (row["url"],)).fetchone()[0]
        except ERRORS as exc:
            with db:
                # 隔离链接重试时遇到网络错误，保留原状态，避免未加载模型时自动放行。
                if row["status"] in ("视觉隔离", "识别失败"):
                    store.finish(db, row["url"], row["status"], reason(exc), row["digest"],
                                 (row["width"], row["height"]), row["format"])
                else:
                    store.finish(db, row["url"], "失败", reason(exc))


def run(args, progress=lambda message="": None):
    folder = args.storage / "crawl"
    folder.mkdir(parents=True, exist_ok=True)
    with review_lock(folder), closing(store.open_store(folder)) as db:
        if args.report:
            print(store.report(db))
            for row in db.execute("SELECT reason,count(*) FROM unreadable GROUP BY reason"):
                print("旧图仅按摘要判重", *row)
            for row in db.execute("SELECT source,reason FROM failures ORDER BY rowid DESC LIMIT 10"):
                print(*row)
            for row in db.execute("""SELECT source,reason,count(*) FROM links
                                     WHERE status IN ('失败','不支持','识别失败','视觉隔离') GROUP BY source,reason"""):
                print(*row)
            for row in db.execute("""SELECT status,score,threshold,url FROM links JOIN vision_scores USING(url,digest)
                                     WHERE status IN ('视觉隔离','候选') ORDER BY checked DESC,links.rowid DESC LIMIT 10"""):
                print(row["status"], "奶蛙分数", row["score"], "阈值", row["threshold"], row["url"])
            for row in db.execute("SELECT url,reason FROM pages WHERE reason!='' ORDER BY checked DESC LIMIT 10"):
                print(*row)
            return
        failures = []
        classifier = load_vision(args) if args.limit else None
        if classifier is not None:
            progress(f"已启用奶蛙识别，阈值 {classifier.threshold:.4f}")
        excluded = previous_sites(db, args.inbox) if args.new_sites else set()
        if excluded:
            print(f"本轮排除 {len(excluded)} 个历史来源和图片主机", flush=True)
        with httpx.Client(timeout=25, trust_env=False, limits=httpx.Limits(max_keepalive_connections=0)) as client:
            web = Web(client, progress, db)
            if not args.resume:
                failures = discover(db, feeds(args, web, db, excluded), args.discover, progress, excluded)
            if args.limit:
                collect(db, web, args.storage, args.inbox, args.limit, args.min_edge, args.cache_mb, excluded,
                        classifier=classifier, retry_vision=args.retry_vision, retry_duplicates=args.retry_duplicates)
        print(store.report(db), flush=True)
        return failures


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=PRESETS, action="append", help="指定内置来源，可重复")
    parser.add_argument("--seed", action="append", default=[], help="公开 HTTPS 相册入口，可重复")
    parser.add_argument("--follow-sites", action="store_true", help="允许从相册跟随明确提到奶蛙的跨站链接")
    parser.add_argument("--new-sites", action="store_true", help="仅采集过往未检查的来源及图片主机")
    parser.add_argument("--query", action="append", default=[], help="Brave 图片搜索词，需环境变量密钥")
    parser.add_argument("--pages", type=int, default=2, help="每个相册或搜索的页数上限")
    parser.add_argument("--discover", type=int, default=3000, help="每个来源每轮最多新增的链接数")
    parser.add_argument("--limit", type=int, default=30, help="每轮最多尝试的原图数量，0 只收集链接")
    parser.add_argument("--min-edge", type=int, default=1024, help="短边下限")
    parser.add_argument("--cache-mb", type=int, default=2048, help="原件缓存上限，预留 25 MiB")
    parser.add_argument("--interval", type=int, default=0, help="每轮结束后等待多少分钟，默认只执行一轮")
    parser.add_argument("--storage", type=Path, default=storage_root(), help="后台媒体根目录")
    parser.add_argument("--inbox", type=Path, default=PROJECT / "inbox", help="只读比对的待审目录")
    vision = parser.add_mutually_exclusive_group()
    vision.add_argument("--vision-model", type=Path, help="指定视觉模型，默认自动读取媒体根目录的 crawl/naiwa-vision.json")
    vision.add_argument("--no-vision", action="store_true", help="本轮停用奶蛙识别，保留隔离记录")
    retry = parser.add_mutually_exclusive_group()
    retry.add_argument("--retry-vision", action="store_true", help="仅重新下载并识别隔离或识别失败的链接，需要模型")
    retry.add_argument("--retry-duplicates", action="store_true", help="仅复查旧版未记录原件摘要的重复链接")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--report", action="store_true", help="仅输出累计统计和错误原因")
    modes.add_argument("--resume", action="store_true", help="仅处理已发现的链接")
    args = parser.parse_args(argv)
    if args.retry_duplicates:
        if args.report or args.new_sites or not args.limit:
            parser.error("复查旧重复链接需要允许历史来源和下载原图")
        args.resume = True
    if args.retry_vision:
        if args.no_vision or args.report or args.new_sites or not args.limit:
            parser.error("重新识别需要启用视觉模型、允许历史来源和下载原图")
        args.resume = True
    if not (1 <= args.pages <= 100 and 1 <= args.discover <= 50000 and 0 <= args.limit <= 5000
            and 1 <= args.min_edge <= 5000 and args.cache_mb >= 25
            and (args.interval == 0 or args.interval >= 15)):
        parser.error("参数超出范围，循环间隔最少 15 分钟")
    if args.query and not os.environ.get("BRAVE_SEARCH_API_KEY"):
        parser.error("使用跨站搜索前请设置 BRAVE_SEARCH_API_KEY")
    return args


if __name__ == "__main__":
    options = parse_args()
    while True:
        try:
            run(options)
        except (OSError, sqlite3.Error, ValueError) as error:
            sys.exit(f"无法更新候选目录，检查磁盘空间和并发任务。{reason(error)}")
        if not options.interval or options.report:
            break
        time.sleep(options.interval * 60)
