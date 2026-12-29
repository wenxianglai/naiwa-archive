import gzip
import hashlib
import json
from contextlib import closing
from io import BytesIO
from unittest.mock import Mock, call, patch

import httpx
import pytest
from PIL import Image, ImageOps

from admin.crawler import Jobs, Stopped
from scripts import crawl_store as store
from scripts import crawl_web as crawl
from scripts import public_web, web_sources
from scripts.web_sources import Album, Link
from tests.test_dashboard import _AdminCase, _gradient, _picture, _undo_body
from tests.test_download_images import image_bytes


def test_gzip_response_caps_input_and_output():
    def response(data):
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(data))
    page = "奶蛙".encode() * 5000
    encoded = gzip.compress(page)
    assert public_web.limited_body(response(encoded), len(page)) == page
    for bad, limit in [(encoded, 1000), (encoded[:-3], len(page)), (encoded + b"tail", len(page)),
                       (gzip.compress(b"x"), 3), (b"bad", 100)]:
        with pytest.raises(ValueError):
            public_web.limited_body(response(bad), limit)


def test_bilibili_public_covers_only():
    web = Mock()
    page = "https://www.bilibili.com/video/BV14oJC6QEWq/"
    work = dict(title="奶蛙出游", bvid="BV14oJC6QEWq", owner={"name": "画师"},
                pic="http://i1.hdslb.com/bfs/archive/a123.jpg")
    state = dict(videoData=work, related=[
        dict(work, title="无关", bvid="BV1z8Lj6DEk2"), dict(work, bvid="BV1JVLh6fELc", pic="//evil.org/a.jpg"),
        dict(work, bvid="../secret"), None])
    web.get.return_value = page, ("window.__INITIAL_STATE__ = " + json.dumps(state) + ";other()").encode()
    doc = web_sources.album(web, page)
    assert doc.links == [Link("https://i1.hdslb.com/bfs/archive/a123.jpg", page, "奶蛙出游", "画师")]
    assert doc.related == [page, "https://www.bilibili.com/video/BV1JVLh6fELc/"]


def test_directory_limits_static_entries_to_public_album():
    web = Mock()
    web.get.side_effect = [("", b'<script src="/assets/js/data.js?v=2.11" defer></script>'),
                           ("", b'const MEMES = [\n{file: "m08_art.png", title: "ok"},\n'
                                b'{file: "m01_new.gif", title: "animated"},\n'
                                b'{file: "../bad.jpg", title: "bad"}\n];\n'
                                b'{file: "m10_foo.jpg", title: "not a meme"}')]
    item, = web_sources.directory(web)
    assert item.url == "https://nailong.noshower.com/assets/memes/m08_art.png"
    assert web.get.call_args_list[1].args[0] == "https://nailong.noshower.com/assets/js/data.js?v=2.11"


def test_gengtu_detail_links_and_original():
    doc = Album("https://gengtu.net/memes/origin/nai-wa/")
    doc.feed('<a href="/memes/example/" aria-label="奶蛙"></a><a href="?page=2#related-memes">2</a>')
    assert list(web_sources.next_pages(doc, False)) == [
        "https://gengtu.net/memes/origin/nai-wa/?page=2", "https://gengtu.net/memes/example/"]
    doc = Album("https://gengtu.net/memes/example/")
    doc.feed('<title>奶蛙艺术 - 梗图网</title><img alt="奶蛙" src="/thumb.png">'
             '<meta property="og:image" content="https://gengtu.net/image/memes/x.jpg/l">')
    doc.close()
    assert doc.links == [Link("https://gengtu.net/image/memes/x.jpg/l", doc.page, "奶蛙艺术")]


def test_discussion_follows_its_own_replies_and_only_original_images():
    page = "https://www.teapawt.net/user/status/123"
    image = "https://pbs.twimg.com/media/abc-1.jpg?name=orig"
    doc = Album(page + "?cursor=prev")
    doc.feed(f"""<title>奶蛙表情</title><img src="https://other.org/thumb.jpg" alt="奶蛙">
        <a class="still-image" href="{image}"></a><a class="still-image" href="{image}"></a>
        <a class="still-image" href="{image.replace('orig', 'small')}"></a>
        <a class="still-image" href="{image.replace('pbs.twimg.com', 'other.org')}"></a>
        <a href="/user/status/123?cursor=next#r">更多</a>
        <a href="/other/status/456?cursor=next#r">更多</a>""")
    doc.close()
    assert doc.links == [Link(image, page, "奶蛙讨论图 abc-1")]
    assert list(web_sources.next_pages(doc, True)) == [page + "?cursor=next"]


def test_taptap_post_prefers_originals_and_ignores_suggestions():
    page = "https://www.taptap.cn/moment/123"
    image = "https://img2-tc.tapimg.com/moment/etag/abc_1.png"
    doc = Album(page)
    doc.feed(f"""<title>奶蛙合影 - 社区</title>
        <script type="application/ld+json">{{"@type":"DiscussionForumPosting",
          "url":"{page}","author":{{"name":"画师"}}}}</script>
        <meta property="og:image" content="{image}/_tap_ugc.jpg">
        <div class="finder-gallery__stage"><img src="{image}/_tap_ugc.jpg"></div>
        <div class="tap-rich-content__wrapper"><div><img data-src="{image}/_tap_ugc_s.jpg"></div>
          <img src="https://other.example.org/post/1.jpg"></div>
        <img alt="奶蛙" src="https://img2-tc.tapimg.com/moment/etag/other.jpg">
        <a href="/moment/456">奶蛙大笑</a><a href="/app/78">奶蛙游戏</a>""")
    doc.close()
    assert doc.links == [Link(image, page, "奶蛙合影 1", "画师")]
    assert list(web_sources.next_pages(doc, True)) == ["https://www.taptap.cn/moment/456"]


def test_leyuan_album_requires_naiwa_and_numbers_photos():
    page = "https://www.233leyuan.com/post-detail/123"
    prefix = "https://community-hs.233leyuan.com/community/post/"
    for title in ("奶龙", "奶蛙"):
        doc = Album(page)
        doc.feed(f"""<title>{title}</title><div class="media-node-view-inner">
          <img src="{prefix}1.webp"><img src="{prefix}2.jpg"></div><img src="{prefix}3.png">""")
        doc.close()
        assert doc.links == ([] if title == "奶龙" else [
            Link(prefix + "1.webp", page, "奶蛙 1"), Link(prefix + "2.jpg", page, "奶蛙 2")])


def test_article_cover_and_unlabelled_image_metadata():
    page = "https://www.gcores.com/articles/123"
    src = "https://image.gcores.com/abc-2200-1100.png"
    doc = Album(page)
    doc.feed(f"""<title>奶蛙</title>
        <meta property="og:image" content="{src}?x-oss-process=image/resize,w_200">
        <img src="/logo.jpg"><img itemprop="image" data-lazy-src="/art.jpg" src="/blank.jpg">""")
    doc.close()
    assert doc.links == [Link("https://www.gcores.com/art.jpg", page, "奶蛙 1"), Link(src, page, "奶蛙")]


def test_gallery_chooses_originals_and_scopes_pagination(tmp_path):
    web = Mock()
    first = "https://example.org/art"
    web.get.side_effect = [
        (first, b"""<link rel="next" href="/two">
        <a href="https://elsewhere.com/">naiwa</a>
        <img alt="logo" src="/logo.png">
        <a href="/full.webp"><img alt="Naiwa" src="/preview.jpg"></a>
        <img alt="milky frog" srcset="a.jpg 20w, b.jpg 1200w">"""),
        ("https://example.org/two", """<a rel="next" href="/art">上页</a>
        <script type="application/ld+json">{"@graph":[{"@type":"ImageObject",
        "name":"奶蛙","contentUrl":"https://cdn.example.org/p.png"}]}</script>""".encode()),
    ]
    with closing(store.open_store(tmp_path)) as db:
        results = list(crawl.gallery(db, web, first, 8))
    assert web.get.call_count == 2
    assert {x.url for x in results} == {"https://example.org/full.webp", "https://example.org/b.jpg",
                                     "https://cdn.example.org/p.png"}


def test_gallery_resumes_other_sites_and_records_errors(tmp_path):
    first = "https://example.org/"
    web = Mock()
    listing = b"""<a href="https://other.org/post">Naiwa</a>
    <a href="https://other.org/art">milky frog</a>
    <a rel="next" href="https://unrelated.org">next</a>"""
    web.get.side_effect = [(first, listing), ValueError("访问失败"), (first, listing),
                           ("https://other.org/art", b'<img alt="naiwa" src="/art.jpg">')]
    with closing(store.open_store(tmp_path)) as db:
        assert not list(crawl.gallery(db, web, first, 2, True))
        item, = crawl.gallery(db, web, first, 2, True)
        assert item.url == "https://other.org/art.jpg"
        assert [tuple(r) for r in db.execute("SELECT url,reason FROM pages ORDER BY rowid")] == [
            ("https://other.org/post", "访问失败"), ("https://other.org/art", "")]


def test_large_album_keeps_tail_and_stop_saves_batch(tmp_path):
    seed = "https://a.org/"
    web = Mock()
    web.get.return_value = seed, "".join(f'<a href="/{i}">奶蛙</a>' for i in range(550)).encode()
    def interrupted():
        yield Link("https://a.org/one.jpg", seed, "奶蛙")
        raise Stopped
    with closing(store.open_store(tmp_path)) as db:
        list(crawl.gallery(db, web, seed, 1))
        assert db.execute("SELECT count(*) FROM pages").fetchone()[0] == 550
        with pytest.raises(Stopped):
            crawl.discover(db, [("test", interrupted())], 10, lambda *_: None)
        assert db.execute("SELECT count(*) FROM links").fetchone()[0] == 1


def test_new_sites_skips_history_and_backlog_before_applying_limit(tmp_path):
    with closing(store.open_store(tmp_path / "crawl")) as db:
        past = add(db, 1)
        store.finish(db, past.url, "尺寸不足")
        add(db, 2)
        with patch("scripts.crawl_web.source_records", return_value=[
                ("digest", {"page": "https://www.bilibili.com/video/BV1/", "url": "https://i1.hdslb.com/x.jpg"})]):
            exclude = crawl.previous_sites(db, tmp_path)
        assert exclude == {"example.org", "bilibili.com", "i1.hdslb.com"}
        args = crawl.parse_args(["--new-sites", "--source", "bilibili", "--seed", "https://example.org/"])
        assert args.new_sites and not list(crawl.feeds(args, Mock(), db, exclude))
        fresh = [Link(f"https://art.org/{i}", "https://art.org/", "奶蛙") for i in range(2)]
        other = [Link("https://i1.hdslb.com/old.jpg", "https://art.org/", "奶蛙"), *fresh]
        assert not crawl.discover(db, [("test", other)], 2, lambda *_: None, exclude)
        assert [r["url"] for r in store.queued(db, 2, 1024, exclude)] == [x.url for x in fresh]
        assert len(store.queued(db, 10, 1024)) == 3


def test_discovery_budget_only_counts_new_urls(tmp_path):
    batch = [Link(f"https://a.org/{i}", "https://a.org/", "奶蛙") for i in range(3)]
    with closing(store.open_store(tmp_path)) as db:
        for _ in range(3):
            assert not crawl.discover(db, [("a", iter(batch))], 1, lambda *_: None)
        assert len(store.queued(db, 5, 1)) == 3


def test_wallpaper_downloads_not_thumbnails():
    doc = Album("https://naiwa.meme/wallpaper/w020/")
    doc.feed('<img alt="奶蛙" src="/logo.png"><a href="https://cdn.naiwa.meme/wallpapers/w020.webp" '
             'download="奶蛙委屈手机壁纸.webp">免费下载</a>')
    assert doc.links == [Link("https://cdn.naiwa.meme/wallpapers/w020.webp", doc.page, "奶蛙委屈手机壁纸")]
    web = Mock()
    albums = {k: {"label": "立绘", "files": ["naiwa1.jpg", "../bad.png"]}
              for k in ("wallpapers", "avatars", "emoji-packs")}
    web.get.return_value = ("", ("window.ASSET_MANIFEST = " + json.dumps(albums) + ";").encode())
    assert len(list(web_sources.milkyfrog(web))) == 3


def test_provider_originals_and_safe_tags():
    doc = Album("https://steamcommunity.com/workshop/browse/")
    doc.feed('<a href="/sharedfiles/filedetails/?id=1"><img alt="奶蛙" '
             'src="https://images.steamusercontent.com/ugc/1/?imw=322"></a>')
    assert doc.links[0].url == "https://images.steamusercontent.com/ugc/1/"
    web = Mock()
    rows = [{"id": "5", "xRestrict": 1}, {"id": "4", "xRestrict": 0, "title": "雪", "userName": "作者"}]
    data = [{"urls": {"original": f"https://i.pximg.net/img-original/{i}.jpg"}} for i in range(2)]
    web.get.side_effect = [("", json.dumps({"body": {"illustManga": {"data": rows}}})),
                           ("", json.dumps({"body": data}))]
    assert [x.title for x in web_sources.pixiv(web, [1], {})] == ["雪 1", "雪 2"]
    assert "mode=safe" in web.get.call_args_list[0].args[0]
    rows[1]["pageCount"] = 2
    web.get.side_effect = [("", json.dumps({"body": {"illustManga": {"data": rows}}}))]
    assert not list(web_sources.pixiv(web, [1], {"https://www.pixiv.net/artworks/4": 2}))


def test_refresh_first_and_continue_backfill(tmp_path):
    web = Mock()
    page = ("https://steamcommunity.com/workshop/browse/",
            b'<a href="/sharedfiles/filedetails/?id=1"><img alt="naiwa" '
            b'src="https://images.steamusercontent.com/ugc/1/"></a>')
    web.get.side_effect = [page, page, page, page, page, (page[0], b""), page, page]
    with closing(store.open_store(tmp_path)) as db:
        for _ in range(4):
            list(crawl.paginated(db, "steam", web, 2))
    assert [call.args[0].split("&p=")[-1] for call in web.get.call_args_list] == [
        "1", "2", "1", "3", "1", "4", "1", "2"]


def test_discovery_survives_missing_detail_and_irrelevant_page(tmp_path):
    web = Mock(blocked=set())
    rows = [dict(id=str(i), xRestrict=0, title=str(i), userName="作者") for i in range(3)]
    detail = ("", json.dumps({"body": [{"urls": {"original": "https://i.pximg.net/img-original/a.jpg"}}]}))
    web.get.side_effect = [("", json.dumps({"body": {"illustManga": {"data": rows}}})),
                           detail, ValueError("站点返回 404"), detail]
    with closing(store.open_store(tmp_path)) as db:
        assert [x.title for x in crawl.paginated(db, "pixiv", web, 1)] == ["0", "2"]
        assert db.execute("SELECT reason FROM failures").fetchone()[0] == "站点返回 404"
    web.get.side_effect = [
        ("https://steamcommunity.com/", b'<a rel="next" href="/two">next</a>'),
        ("https://steamcommunity.com/", b'<a href="/sharedfiles/filedetails/?id=1"><img alt="naiwa" '
                                        b'src="https://images.steamusercontent.com/ugc/1/"></a>')]
    assert len(list(web_sources.steam(web, [1, 2]))) == 1


def test_repository_discovery_pins_version_and_skips_unchanged(tmp_path):
    web = Mock(blocked=set())
    repo = dict(full_name="example/naiwa", description="奶蛙表情包", default_branch="main",
                fork=False, archived=False, size=500, pushed_at="2026-12-01")
    search = ("", json.dumps({"items": [repo, dict(repo, full_name="skip/me", fork=True)]}))
    blob = dict(path="images/奶蛙.jpg", size=1234, mode="100644", type="blob")
    commit = "e" * 40
    web.get.side_effect = [search, search, ("", json.dumps({"object": {"sha": commit}})),
                           ("", json.dumps({"tree": [blob, dict(blob, path="secret.txt"),
                                                     dict(blob, path="docs/alipay.png"),
                                                     dict(blob, path="icons/naiwa.png")]})), search, search]
    with closing(store.open_store(tmp_path)) as db:
        item, = crawl.github(db, web, 1)
        assert item.url.startswith(f"https://raw.githubusercontent.com/example/naiwa/{commit}/images/")
        assert item.title == "奶蛙" and f"/blob/{commit}/" in item.page
        assert not list(crawl.github(db, web, 1))
        assert web.get.call_count == 6


def test_brave_uses_original_not_proxy():
    def reply(request):
        assert request.headers["X-Subscription-Token"] == "test"
        assert request.url.params["safesearch"] == "strict"
        return httpx.Response(200, json={"results": [
            {"title": "奶蛙", "url": "https://a.org/post", "thumbnail": {"src": "proxy"},
             "properties": {"url": "https://cdn.org/original.png"}}]})
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        hit, = web_sources.brave(client, "奶蛙", "test")
    assert hit.url == "https://cdn.org/original.png"


@pytest.mark.parametrize("url", ["http://a.org/", "https://a.org:8000", "https://a:b@a.org", "file:///x"])
def test_reject_unsafe_url(url):
    with pytest.raises(ValueError):
        public_web.public_url(url)


@pytest.mark.parametrize("agent", ["*", public_web.AGENT])
def test_multiple_robots_groups(agent):
    paths, delay = public_web.robots(
        f"User-agent: {agent}\nDisallow: /one\n\nUser-agent: {agent}\nDisallow: /two\nCrawl-delay: 2.5".encode())
    assert delay == 2.5
    for path in ("one", "two"):
        assert not public_web.permitted(paths, httpx.URL(f"https://example.org/{path}"))


def test_pinned_address_robots_cookies_and_redirect(monkeypatch, tmp_path):
    monkeypatch.setattr(public_web.time, "sleep", lambda _: None)
    def lookup(host, *args, **kwargs):
        ip = "10.0.0.1" if host == "private.org" else "1.1.1.1"
        return [(None, None, None, None, (ip, 443))]
    monkeypatch.setattr(public_web.socket, "getaddrinfo", lookup)
    paths = []

    def handle(request):
        assert request.url.host == "1.1.1.1"
        assert request.headers["host"] == request.extensions["sni_hostname"] == "example.org"
        assert "cookie" not in request.headers
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\nDisallow: /deny\nDisallow: /*/private$",
                                  headers={"Set-Cookie": "a=b"})
        if request.url.path == "/go":
            return httpx.Response(302, headers={"Location": "https://private.org/image"})
        return httpx.Response(429, headers={"Retry-After": "7200"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client, closing(store.open_store(tmp_path)) as db:
        web = public_web.Web(client, db=db)
        with pytest.raises(ValueError, match="不允许"):
            web.get("https://example.org/deny")
        with pytest.raises(ValueError, match="不允许"):
            web.get("https://example.org/foo/private")
        with pytest.raises(ValueError, match="非公网"):
            web.get("https://example.org/go")
        with pytest.raises(httpx.HTTPStatusError):
            web.get("https://example.org/limited")
        with pytest.raises(ValueError, match="暂停"):
            web.get("https://example.org/again")
        assert db.execute("SELECT resume_at FROM pauses").fetchone()[0] > public_web.time.time() + 7000
        with pytest.raises(ValueError, match="暂停"):
            public_web.Web(client, db=db).get("https://example.org/another-round")
    assert paths == ["/robots.txt", "/go", "/limited"]


def add(db, i, source="test"):
    link = Link(f"https://example.org/{i}.png", "https://example.org/gallery", f"奶蛙 {i}", "画师")
    store.register_many(db, [store.registration(source, link)])
    return link


def test_visual_match_tolerates_sparse_resampling_artifacts_only():
    refs = store.Similar()
    original = bytes([80, 80, 80, 255]) * 1024
    refs.add("old", 893, 1600, original)
    changed = bytearray(original)
    changed[:3] = bytes([108] * 3)
    assert refs.match(1143, 2048, bytes(changed)) == "old"
    changed[:3] = bytes([230] * 3)
    assert refs.match(1143, 2048, bytes(changed)) is None


def test_crawl_retries_unreadable_original_before_deduplicating(tmp_path):
    root = tmp_path / "media"
    original = root / "original/1.png"
    original.parent.mkdir(parents=True)
    raw = _picture(1)
    original.write_bytes(raw)
    with patch("pathlib.Path.read_bytes", side_effect=PermissionError), pytest.raises(PermissionError):
        crawl.library(root, tmp_path / "inbox")
    files, known, _ = crawl.library(root, tmp_path / "inbox")
    digest = hashlib.sha256(raw).hexdigest()
    assert digest in known and files[digest] == original


def test_incremental_retries_and_dedup(tmp_path):
    root = tmp_path / "media"
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "one.png").write_bytes(_picture(1))
    (root / "original").mkdir(parents=True)
    (root / "original/1-old.png").write_bytes(_picture(2))
    src = _gradient(False)
    buf = BytesIO()
    with Image.open(BytesIO(src)) as im:
        ImageOps.mirror(im).save(buf, "PNG")
    web = Mock(blocked=set())
    web.get.side_effect = [("", _picture(1)), ("", _picture(2)), ("", src),
                           ("", buf.getvalue()), ("", b"bad"), ("", _picture(3, (6, 6)))]
    with closing(store.open_store(root / "crawl")) as db:
        for i in range(6):
            add(db, i)
        add(db, 0)
        crawl.collect(db, web, root, inbox, 3, 10, 100)
        crawl.collect(db, web, root, inbox, 3, 10, 100)
        crawl.collect(db, web, root, inbox, 3, 10, 100)
        assert web.get.call_count == 6
        assert [r[0] for r in db.execute("SELECT status FROM links ORDER BY rowid")] == [
            "重复", "重复", "候选", "重复", "失败", "尺寸不足"]
        assert len(store.queued(db, 10, 5)) == 1
        assert len(list(inbox.iterdir())) == 1


def test_removed_reference_reopens_link_and_bad_reference_is_skipped(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "broken.jpg").write_bytes(b"not a jpeg")
    (inbox / "one.png").write_bytes(_picture(1))
    web = Mock(blocked=set())
    web.get.return_value = ("", _picture(1))
    with closing(store.open_store(tmp_path / "crawl")) as db:
        add(db, 1)
        crawl.collect(db, web, tmp_path, inbox, 1, 1, 100)
        assert db.execute("SELECT status FROM links").fetchone()[0] == "重复"
        (inbox / "one.png").unlink()
        crawl.collect(db, web, tmp_path, inbox, 1, 1, 100)
        assert db.execute("SELECT status FROM links").fetchone()[0] == "候选"
        assert db.execute("SELECT count(*) FROM unreadable").fetchone()[0] == 1


def test_vision_only_scores_new_qualified_images(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "one.png").write_bytes(_picture(1))
    original = tmp_path / "original"
    original.mkdir()
    (original / "archive.png").write_bytes(_picture(2))
    folder = tmp_path / "crawl"
    web = Mock(blocked=set())
    web.get.return_value = ("", _picture(3))
    with closing(store.open_store(folder)) as db, db:
        add(db, 0)
        crawl.collect(db, web, tmp_path, inbox, 1, 10, 100)
        db.execute("DROP TABLE vision_scores")  # 模拟启用识别前的旧缓存。
    classifier = Mock(threshold=0.75, side_effect=[0.3, 0.75])
    small = _picture(4, (6, 6))
    mirrored = BytesIO()
    with Image.open(BytesIO(_gradient(False))) as image:
        ImageOps.mirror(image).save(mirrored, "PNG")
    web.get.side_effect = [("", raw) for raw in [
        _picture(1), _picture(2), _picture(3), small, b"GIF89a", _picture(5), _gradient(False), mirrored.getvalue()]]
    with closing(store.open_store(folder)) as db:
        for i in range(1, 9):
            add(db, i)
        crawl.collect(db, web, tmp_path, inbox, 8, 10, 100, classifier=classifier)
        assert classifier.call_args_list == [call(_picture(5)), call(_gradient(False))]
        assert [r[0] for r in db.execute("SELECT status FROM links ORDER BY rowid")] == [
            "候选", "重复", "重复", "重复", "尺寸不足", "不支持", "视觉隔离", "候选", "重复"]
        assert [tuple(r) for r in db.execute("SELECT score,threshold FROM vision_scores ORDER BY score")] == [
            (0.3, 0.75), (0.75, 0.75)]
        assert {r[0] for r in db.execute("SELECT image FROM pictures")} == {_picture(3), _gradient(False)}
        assert not store.queued(db, 10, 10, vision=True)
    assert [p.read_bytes() for p in inbox.iterdir()] == [_picture(1)]
    assert [p.read_bytes() for p in original.iterdir()] == [_picture(2)]


def test_vision_failures_stay_out_of_candidates_and_retry_only_with_model(tmp_path):
    web = Mock(blocked=set())
    web.get.return_value = ("", _picture(1))
    classifier = Mock(threshold=0.65, side_effect=[RuntimeError(), float("nan"), 1.01, 0.9])
    with closing(store.open_store(tmp_path / "crawl")) as db:
        for i in range(3):
            add(db, i)
        args = (db, web, tmp_path, tmp_path / "inbox", 3, 10, 100)
        crawl.collect(*args, classifier=classifier)
        assert db.execute("SELECT count(*) FROM links WHERE status='识别失败'").fetchone()[0] == 3
        assert not db.execute("SELECT 1 FROM pictures").fetchone()
        assert not store.queued(db, 3, 10, vision=True)
        db.execute("UPDATE links SET checked=checked-3601")
        assert not store.queued(db, 3, 10)
        assert len(store.queued(db, 3, 10, vision=True)) == 3
        crawl.collect(*args, classifier=classifier)
        assert db.execute("SELECT count(*) FROM pictures").fetchone()[0] == 1
        assert classifier.call_count == 4


def test_vision_model_selection_and_load_failure(tmp_path):
    options = ["--storage", str(tmp_path), "--resume"]
    model = tmp_path / "custom.json"
    with patch.dict("sys.modules", {"scripts.naiwa_vision": None}):
        assert crawl.load_vision(crawl.parse_args(options)) is None
        with pytest.raises(ValueError, match="找不到视觉模型"):
            crawl.run(crawl.parse_args([*options, "--retry-vision"]))
        with pytest.raises(ValueError, match="找不到视觉模型"):
            crawl.run(crawl.parse_args([*options, "--vision-model", str(model)]))
    model.touch()
    loader = Mock(side_effect=ValueError("文件损坏"))
    with patch.dict("sys.modules", {"scripts.naiwa_vision": Mock(load_filter=loader)}), patch.object(crawl, "Web") as web:
        with pytest.raises(ValueError, match="文件损坏"):
            crawl.run(crawl.parse_args([*options, "--vision-model", str(model)]))
        loader.assert_called_once_with(model)
        web.assert_not_called()
    with pytest.raises(SystemExit):
        crawl.parse_args([*options, "--retry-vision", "--no-vision"])


def test_vision_default_model_report_and_manual_retry(tmp_path, capsys):
    folder = tmp_path / "crawl"
    with closing(store.open_store(folder)) as db:
        link = add(db, 0)
    model = folder / "naiwa-vision.json"
    model.touch()
    options = ["--storage", str(tmp_path), "--inbox", str(tmp_path / "inbox"), "--min-edge", "10"]
    loader = Mock(return_value=Mock(threshold=0.7, side_effect=[0.2, 0.8]))
    web = Mock(blocked=set())
    web.get.side_effect = [("", _picture(1)), ValueError("下载失败"), ("", _picture(1))]
    with patch.dict("sys.modules", {"scripts.naiwa_vision": Mock(load_filter=loader)}), patch.object(crawl, "Web", return_value=web):
        crawl.run(crawl.parse_args([*options, "--resume"]))
        crawl.run(crawl.parse_args([*options, "--report"]))
        assert f"视觉隔离 奶蛙分数 0.2 阈值 0.7 {link.url}" in capsys.readouterr().out
        crawl.run(crawl.parse_args([*options, "--resume", "--no-vision"]))
        loader.assert_called_once_with(model)
        assert web.get.call_count == 1
        with closing(store.open_store(folder)) as db:
            add(db, 1)
        for _ in range(2):
            crawl.run(crawl.parse_args([*options, "--retry-vision"]))
    with closing(store.open_store(folder)) as db:
        assert [r[0] for r in db.execute("SELECT status FROM links ORDER BY rowid")] == ["候选", "待抓取"]
        assert db.execute("SELECT score FROM vision_scores").fetchone()[0] == 0.8
    assert [c.args[0] for c in web.get.call_args_list] == [link.url] * 3


class TestWebAdmin(_AdminCase):
    def stage(self, raw):
        with closing(store.open_store(self.root / "crawl")) as db:
            add(db, 1)
            web = Mock(blocked=set())
            web.get.return_value = ("", raw)
            crawl.collect(db, web, self.root, self.inbox, 1, 1, 100)

    async def preview(self):
        response = await self.admin.post("/inbox/download/preview",
                                         json={"source": "奶蛙", "limit": 1, "catalog": "web"})
        assert response.status_code == 200, response.text
        return response.json()["items"]

    async def test_offline_preview_confirm_and_undo(self):
        self.stage(image_bytes("WEBP"))
        with patch("scripts.download_images.Fetcher.get", side_effect=AssertionError):
            item, = await self.preview()
            assert item["web"] and item["credit"] == "画师" and not self.inbox.exists()
            thumb = await self.admin.get(f"/inbox/download/{item['token']}/thumbnail")
            assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/png"
            result = (await self.admin.post("/inbox/download", json={"token": item["token"]})).json()
            assert result["added"] and result["state"] == "waiting"
            assert (self.inbox / "奶蛙 1.png").is_file()
            assert not await self.preview()
            assert not (await self.admin.get("/library")).json()["items"]
            undo = _undo_body(result)
            await self.admin.post("/inbox/undo", json=undo)
            next_item, = await self.preview()
            latest = (await self.admin.post("/inbox/download", json={"token": next_item["token"]})).json()
            assert latest["digest"] == result["digest"]
            source = self.inbox / ".sources" / f"{result['digest']}.json"
            metadata = source.read_bytes()
            assert (await self.admin.post("/inbox/undo", json=undo)).json() == {"removed": []}
            assert (self.inbox / "奶蛙 1.png").is_file() and source.read_bytes() == metadata
            removed = await self.admin.post("/inbox/undo", json=_undo_body(latest))
            assert removed.json() == {"removed": [result["digest"]]}
            assert not source.exists() and not (self.inbox / "奶蛙 1.png").exists()

    async def test_cached_file_verified_and_race_rechecked(self):
        self.stage(_picture(2))
        item, = await self.preview()
        self.ingest_picture(2)
        response = await self.admin.post("/inbox/download", json={"token": item["token"]})
        assert not response.json()["added"]
        with closing(store.open_store(self.root / "crawl")) as db, db:
            db.execute("UPDATE pictures SET image=?", (_picture(3),))
        assert (await self.admin.post("/inbox/download", json={"token": item["token"]})).status_code == 422

    async def test_new_visual_duplicate_after_preview(self):
        src = _gradient(False)
        self.stage(src)
        item, = await self.preview()
        self.inbox.mkdir()
        with Image.open(BytesIO(src)) as im:
            im.save(self.inbox / "new.png")
        result = (await self.admin.post("/inbox/download", json={"token": item["token"]})).json()
        assert not result["added"]
        assert result["digest"] == hashlib.sha256((self.inbox / "new.png").read_bytes()).hexdigest()
        assert not await self.preview()
        (self.inbox / "new.png").unlink()
        assert len(await self.preview()) == 1

    async def test_hub_after_web_visual_duplicate(self):
        src = _gradient(False)
        self.stage(src)
        item, = await self.preview()
        self.inbox.mkdir()
        (self.inbox / "bad.png").write_bytes(b"bad")
        added = (await self.admin.post("/inbox/download", json={"token": item["token"]})).json()
        assert added["added"]
        buf = BytesIO()
        with Image.open(BytesIO(src)) as im:
            im.save(buf, "PNG")
        raw = buf.getvalue()
        hub = store.Candidate("https://a.org/a.png", "https://a.org/", "奶蛙", {"format": "png"})
        with patch("admin.downloads.Downloads.download", return_value=(hub, raw, hashlib.sha256(raw).hexdigest())):
            result = (await self.admin.post("/inbox/download", json={"token": "hub"})).json()
        assert not result["added"] and result["digest"] == added["digest"]

    async def test_crawl_waits_for_manual_start(self):
        with patch("admin.crawler.Thread") as thread:
            for _ in range(2):
                assert not (await self.admin.get("/inbox/crawl")).json()["running"]
            thread.assert_not_called()
            assert (await self.admin.post("/inbox/crawl", json={})).json()["running"]
            thread.return_value.start.assert_called_once_with()
            assert thread.call_args.kwargs["args"] == (False,)

    async def test_job_controls(self):
        with closing(store.open_store(self.root / "crawl")) as db, db:
            link = add(db, 1)
            store.finish(db, link.url, "失败", "HTTP 429")
            store.finish(db, add(db, 2).url, "尺寸不足")
        status = (await self.admin.get("/inbox/crawl")).json()
        assert status["issue"] == "test HTTP 429" and status["small"] == status["failed"] == 1
        with patch("admin.crawler.Thread") as thread:
            assert (await self.admin.post("/inbox/crawl?new_sites=true")).json()["running"]
            assert thread.call_args.kwargs["args"] == (True,)
            assert (await self.admin.post("/inbox/crawl")).status_code == 409
            assert "停止" in (await self.admin.post("/inbox/crawl/stop")).json()["message"]
        job = Jobs(self.root, self.inbox)
        job.cancel.set()
        with patch("scripts.public_web.address", side_effect=AssertionError):
            job._run()
        assert "已停止" in job.message
