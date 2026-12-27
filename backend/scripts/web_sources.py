"""公开图源只给出候选。尺寸、编码和摘要必须从下载的字节重新计算。"""
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import quote, urlencode, urljoin, urlsplit

import httpx

from scripts.public_web import public_url


@dataclass(frozen=True)
class Link:
    url: str
    page: str
    title: str
    credit: str = ""


def relevant(text):
    return any(word in text.casefold() for word in ("奶蛙", "naiwa", "milky frog", "milkyfrog"))


def largest(value):
    choices = []
    for part in value.split(","):
        fields = part.split()
        if len(fields) == 2 and re.fullmatch(r"\d{1,6}w", fields[1]):
            choices.append((int(fields[1][:-1]), fields[0]))
    return max(choices, default=(0, ""))[1]


COMMUNITY_POST = re.compile(r"https://www\.(?:taptap\.cn/moment|233leyuan\.com/post-detail)/\d+/?")


class Album(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.links: list[Link] = []
        self.pages: list[str] = []
        self.related: list[str] = []
        self.title = ""
        self.anchor = ""
        self.caption = ""
        self.download = ""
        self.section = ""
        self.data = ""
        self.cover = ""
        self.credit = ""
        self.sections: list[bool] = []
        self.photos: dict[str, None] = {}
        self.community = COMMUNITY_POST.fullmatch(page)
        self.thread = re.fullmatch(r"https://www\.teapawt\.net/\w+/status/\d+", page.split("?")[0])

    def attachment(self, attrs):
        # 只取当前讨论的静态原图。转发者未必是作者，保留帖子链接，署名留空。
        href = attrs.get("href", "")
        if "still-image" in attrs.get("class", "").split() and re.fullmatch(
                r"https://pbs\.twimg\.com/media/[\w-]+\.(?:jpg|png|webp)\?name=orig", href):
            self.photos[href] = None
        elif href.startswith(urlsplit(self.page).path + "?cursor=") and href.endswith("#r"):
            self.pages.append(urljoin(self.page, href[:-2]))

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if self.thread and tag != "title":
            if tag == "a" and relevant(self.title):
                self.attachment(a)
            return
        if tag == "div" and self.community:
            classes = a.get("class", "").split()
            body = bool(self.sections and self.sections[-1])
            body |= any(c in classes for c in ("tap-rich-content__wrapper", "finder-gallery__stage",
                                                "media-node-view-inner"))
            self.sections.append(body)
        if tag == "title" or (tag == "script" and a.get("type") == "application/ld+json"):
            self.section = tag
            self.data = ""
        if tag == "meta" and a.get("property") == "og:image":
            self.cover = a.get("content", "")
        if tag in ("a", "link") and "next" in a.get("rel", "").lower().split():
            self.pages.append(urljoin(self.page, a.get("href", "")))
        if tag == "a":
            self.anchor = urljoin(self.page, a.get("href", ""))
            self.download = a.get("download", "")
            self.caption = self.download or a.get("title") or a.get("aria-label", "")
            if urlsplit(self.page).hostname == "gengtu.net" and re.fullmatch(
                    r"\?page=\d+(?:#related-memes)?", a.get("href", "")):
                self.pages.append(self.anchor)
            if urlsplit(self.page).hostname == "naiwa.meme" and re.fullmatch(
                    r"/wallpaper/w\d+/", urlsplit(self.anchor).path):
                self.pages.append(self.anchor)
        if tag == "img":
            if self.community:
                if self.sections and self.sections[-1]:
                    src = a.get("data-src") or a.get("src", "")
                    if self.page.startswith("https://www.taptap.cn/"):
                        original = re.fullmatch(
                            r"(https://img\d?-tc\.tapimg\.com/moment/etag/[\w-]+\.(?:png|jpg|webp))"
                            r"(?:/_tap_ugc(?:_[ms])?\.jpg)?", src)
                        if original:
                            self.photos[original[1]] = None
                    elif re.fullmatch(r"https://community-hs\.233leyuan\.com/community/post/[\w-]+\.(?:webp|jpg|png)", src):
                        self.photos[src] = None
                return
            if urlsplit(self.page).hostname == "gengtu.net":
                return
            name = a.get("alt") or a.get("title") or self.caption
            self.caption = name
            src = (a.get("data-original") or largest(a.get("data-srcset") or a.get("srcset", ""))
                   or a.get("data-lazy-src") or a.get("data-src") or a.get("src"))
            if not src:
                return
            if not relevant(name):
                if name or a.get("itemprop") != "image" or not relevant(self.title):
                    return
                name = f"{self.title[:34]} {len(self.links) + 1}"
            image = urljoin(self.page, src)
            if urlsplit(self.page).hostname == "naiwa.meme":
                return
            if urlsplit(self.page).hostname == "memebako.com" and "奶蛙壁纸 · " in name:
                name = name[name.index("奶蛙壁纸 · "):]
            if urlsplit(self.page).hostname == "steamcommunity.com":
                if (urlsplit(image).hostname == "images.steamusercontent.com"
                        and "/sharedfiles/filedetails/" in self.anchor):
                    self.links.append(Link(image.split("?")[0], self.anchor, name))
            elif re.search(r"\.(?:png|jpe?g|webp)$", urlsplit(self.anchor).path, re.I):
                self.links.append(Link(self.anchor, self.page, name))
            elif not any(prefix in image for prefix in ("/thumb/", "/thumb-s/", "/thumbs/")):
                self.links.append(Link(image, self.page, name))

    def handle_data(self, data):
        if self.section:
            self.data += data
        elif self.anchor:
            self.caption += data.strip()

    def handle_endtag(self, tag):
        if tag == "div" and self.sections:
            self.sections.pop()
        if tag == "a":
            if self.anchor and relevant(self.caption):
                if re.search(r"\.(?:png|jpe?g|webp)$", urlsplit(self.anchor).path, re.I):
                    label = self.download if relevant(self.download) else self.caption
                    name = re.sub(r"\.(?:png|jpe?g|webp)$", "", label, flags=re.I)
                    self.links.append(Link(self.anchor, self.page, name))
                else:
                    self.related.append(self.anchor)
            self.anchor = self.caption = self.download = ""
        if tag == self.section:
            self.section = ""
            if tag == "title":
                self.title = self.data.strip()
            else:
                try:
                    self.structured(json.loads(self.data))
                except (ValueError, RecursionError):
                    pass

    def structured(self, obj):
        if isinstance(obj, list):
            for child in obj:
                self.structured(child)
        elif isinstance(obj, dict):
            if obj.get("@type") == "DiscussionForumPosting" and obj.get("url") == self.page:
                author = obj.get("author")
                if isinstance(author, dict) and isinstance(author.get("name"), str):
                    self.credit = author["name"]
            src = obj.get("contentUrl")
            title = obj.get("name") or obj.get("caption")
            page = obj.get("url")
            if (obj.get("@type") == "ImageObject" and isinstance(src, str)
                    and isinstance(title, str) and relevant(title)):
                self.links.append(Link(urljoin(self.page, src),
                                       urljoin(self.page, page) if isinstance(page, str) else self.page, title))
            for child in obj.values():
                self.structured(child)

    def close(self):
        super().close()
        if self.thread:
            for image in self.photos:
                key = urlsplit(image).path.split("/")[-1].split(".")[0]
                self.links.append(Link(image, self.page.split("?")[0], "奶蛙讨论图 " + key))
            return
        if self.community:
            self.links.clear()
            self.pages.clear()
            self.related = [url for url in self.related if COMMUNITY_POST.fullmatch(url)]
            if relevant(self.title):
                for i, image in enumerate(self.photos, 1):
                    name = self.title.split(" - ")[0][:34]
                    self.links.append(Link(image, self.page, f"{name} {i}", self.credit))
            return
        if (re.fullmatch(r"https://www\.gcores\.com/articles/\d+/?", self.page)
                and re.fullmatch(r"https://image\.gcores\.com/[\w-]+\.(?:png|jpg|webp)\?x-oss-process=image/resize,[^&]+",
                                 self.cover)):
            self.cover = self.cover.split("?")[0]
        if self.cover and relevant(self.title) and urlsplit(self.page).hostname == "gengtu.net":
            if self.cover.startswith("https://gengtu.net/image/memes/") and self.cover.endswith("/l"):
                self.links.append(Link(self.cover, self.page, self.title.split(" - ")[0]))
        elif self.cover and relevant(self.title) and urlsplit(self.page).hostname != "naiwa.meme":
            self.links.append(Link(urljoin(self.page, self.cover), self.page, self.title))


def album(web, url):
    page, raw = web.get(url)
    parser = Album(page)
    html = raw.decode("utf8", "replace")
    if re.fullmatch(r"https://www\.bilibili\.com/video/BV[a-zA-Z0-9]{10}/?", page):
        bilibili(parser, html)
        return parser
    parser.feed(html)
    parser.close()
    return parser


def bilibili(doc, html):
    # 只读页面公开的静态封面和相关推荐，不执行脚本或请求视频流。
    marker = re.search(r"window\.__INITIAL_STATE__\s*=\s*", html)
    if not marker:
        raise ValueError("没有识别到公开封面信息")
    state, _ = json.JSONDecoder().raw_decode(html, marker.end())
    for work in [state.get("videoData"), *(state.get("related") or [])]:
        if not isinstance(work, dict):
            continue
        title, key, cover = work.get("title"), work.get("bvid"), work.get("pic")
        if not isinstance(title, str) or not isinstance(key, str) or not isinstance(cover, str):
            continue
        if not relevant(title) or not re.fullmatch(r"BV[A-Za-z0-9]{10}", key):
            continue
        page = f"https://www.bilibili.com/video/{key}/"
        doc.related.append(page)
        if not re.fullmatch(r"(?:https?:)?//i[0-9]+\.hdslb\.com/bfs/archive/[a-f0-9]+\.(?:jpg|png|webp)", cover):
            continue
        owner = work.get("owner")
        credit = owner.get("name") if isinstance(owner, dict) else ""
        doc.links.append(Link("https:" + cover[cover.index("//"):], page, title,
                              credit if isinstance(credit, str) else ""))


def directory(web):
    home = "https://nailong.noshower.com/"
    html = web.get(home)[1].decode("utf8", "replace")
    script = re.search(r"""<script\b[^>]*\bsrc=["'](/assets/js/data\.js(?:\?v=[\d.]+)?)["']""", html)
    if not script:
        raise ValueError("未找到导航站图集入口")
    body = web.get(urljoin(home, script[1]))[1].decode("utf8", "replace")
    # 限定 MEMES 数组，只解析静态文件名和标题，不执行站点脚本。
    block = body.partition("const MEMES = [")[2].partition("];")[0]
    for line in block.splitlines():
        name = re.search(r'\bfile:\s*"(m\d+_[a-zA-Z0-9_-]+\.(?:jpg|jpeg|webp|png))"', line)
        title = re.search(r'\btitle:\s*"([^"]+)"', line)
        if name and title:
            yield Link(home + "assets/memes/" + name[1], home, title[1])


def next_pages(doc, follow_sites):
    home = public_url(doc.page).host
    if home == "naiwa.meme":
        yield from dict.fromkeys(u for u in doc.pages if u.startswith("https://naiwa.meme/wallpaper/"))
        return
    for href in dict.fromkeys(doc.pages + doc.related):
        try:
            target = public_url(href)
        except (ValueError, httpx.InvalidURL):
            continue
        if target.host == home or (follow_sites and href in doc.related):
            yield str(target)


def steam(web, pages):
    for page in pages:
        doc = album(web, "https://steamcommunity.com/workshop/browse/?appid=431960&searchtext=奶蛙&p=" + str(page))
        if not doc.links and not doc.pages:
            return True
        yield from doc.links
    return False


def pixiv(web, pages, known, missing=None):
    for page in pages:
        url = ("https://www.pixiv.net/ajax/search/artworks/奶蛙?word=奶蛙&order=date_d"
               f"&mode=safe&p={page}&s_mode=s_tag_full")
        result = json.loads(web.get(url)[1])["body"]["illustManga"]["data"]
        if not result:
            return True
        for work in result:
            if work.get("xRestrict") != 0 or work.get("isMasked") or not str(work.get("id")).isdigit():
                continue
            key = work["id"]
            detail = f"https://www.pixiv.net/artworks/{key}"
            if known.get(detail) == work.get("pageCount") and detail in known:
                continue
            try:
                images = json.loads(web.get(f"https://www.pixiv.net/ajax/illust/{key}/pages")[1])["body"]
                if not isinstance(images, list) or not images:
                    raise ValueError("作品没有公开原图")
            except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                if missing is None or "www.pixiv.net" in web.blocked:
                    raise
                missing(detail, exc)
                continue
            for i, image in enumerate(images or []):
                original = image["urls"]["original"]
                if original.startswith("https://i.pximg.net/img-original/"):
                    name = work["title"] if len(images) == 1 else f'{work["title"]} {i + 1}'
                    yield Link(original, detail, name, work["userName"])
    return False


def milkyfrog(web):
    home = "https://milkyfrog.vip/"
    raw = web.get(home + "js/gallery-manifest.js")[1].decode("utf8")
    # 仅解析数据，绝不执行远程脚本。
    prefix, sep, data = raw.partition("=")
    if not sep or prefix.strip() != "window.ASSET_MANIFEST":
        raise ValueError("未识别的图集清单")
    albums = json.loads(data.strip().removesuffix(";"))
    for section in ("wallpapers", "avatars", "emoji-packs"):
        page = home + section
        for file in albums[section]["files"]:
            if re.fullmatch(r"[\w-]+\.(?:png|jpe?g|webp)", file, re.I):
                yield Link(page + "/" + quote(file), page, "奶蛙" + albums[section]["label"] + " " + file.split(".")[0])


def verse(web):
    repo = "Nailong-Studio/NaiWa-Verse"
    origin = f"https://raw.githubusercontent.com/{repo}/main/docs/"
    for row in json.loads(web.get(origin + "assets.json")[1])["items"]:
        if row["type"] != "image" or row["category"] in ("pet", "assets", "videos", "fan-videos"):
            continue
        path = quote(row["file"])
        if not re.fullmatch(r"[\w%./-]+\.(?:webp|png|jpe?g)", path, re.I) or ".." in path:
            continue
        yield Link(origin + path, f"https://github.com/{repo}/blob/main/docs/{path}",
                   row["title"], row.get("source") or "")


def repositories(web):
    for word in ("壁纸", "表情包"):
        url = "https://api.github.com/search/repositories?" + urlencode({
            "q": f"奶蛙 {word} in:description", "per_page": 50, "sort": "updated"})
        for repo in json.loads(web.get(url)[1])["items"]:
            name = repo["full_name"]
            description = repo.get("description") or ""
            if (not re.fullmatch(r"[\w-]+/[\w.-]+", name) or repo["fork"] or repo["archived"]
                    or not repo["size"] or name.lower() in ("nailong-studio/naiwa-wallpaper",
                                                          "nailong-studio/naiwa-verse")
                    or "奶蛙" not in description or any(t in description for t in ("桌宠", "隐私政策", "插件"))):
                continue
            yield name, repo["default_branch"], repo["pushed_at"]


def repository_images(web, repo, branch):
    api = f"https://api.github.com/repos/{repo}/git/"
    ref = json.loads(web.get(api + "ref/heads/" + quote(branch))[1])
    commit = ref["object"]["sha"]
    if not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("仓库版本异常")
    tree = json.loads(web.get(api + f"trees/{commit}?recursive=1")[1])
    for item in tree["tree"]:
        path = item["path"]
        if (item["type"] != "blob" or item.get("mode") not in ("100644", "100755")
                or not (0 < item.get("size", 0) <= 25 * 1024**2)
                or not re.search(r"\.(jpg|jpeg|webp|png)$", path, re.I)
                or re.search(r"(^|/)(node_modules|vendor|icons?|screenshots?|thumbs?|logo|favicon|cursors?|"
                             r"preview|alipay|wechat|qrcode|donate|sponsor|收款码|赞赏码)([./_-]|$)", path, re.I)):
            continue
        title = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        yield Link(f"https://raw.githubusercontent.com/{repo}/{commit}/{quote(path)}",
                   f"https://github.com/{repo}/blob/{commit}/{quote(path)}", title)
    if tree.get("truncated"):
        raise ValueError("仓库返回的目录不完整")


def brave(client, query, key):
    # 密钥只发往固定接口，采集图片时不复用请求头，不跟随接口重定向。
    url = "https://api.search.brave.com/res/v1/images/search?"
    response = client.get(url + urlencode({"q": query, "count": 100, "safesearch": "strict"}),
                          headers={"X-Subscription-Token": key}, follow_redirects=False)
    response.raise_for_status()
    for hit in response.json()["results"]:
        original = (hit.get("properties") or {}).get("url")
        if original and hit.get("url") and relevant(hit.get("title") or ""):
            yield Link(original, hit["url"], hit["title"])
