"""Match public Naiwa Hub gallery cards to the community's original-file index."""
import hashlib
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

BASE = "https://raw.githubusercontent.com/fisher-byte/NaiwaHub/main/"
INDEX = BASE + "metadata.json"
HUB = "naiwahub.com"
FORMATS = ("jpg", "png", "webp", "gif")
DETAIL = re.compile(r"/(?:(?:zh|en|ja)/)?memes/([a-zA-Z0-9_-]+)/?")


@dataclass
class Candidate:
    url: str
    page: str
    title: str
    asset: dict | None = None

    def verified_digest(self, raw: bytes) -> str:
        digest = hashlib.sha256(raw).hexdigest()
        if self.asset and (len(raw) != self.asset["bytes"] or digest != self.asset["sha256"]):
            raise ValueError("文件与原件索引的大小或 SHA-256 不符")
        return digest


class Cards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        if tag == "article" and (key := dict(attrs).get("data-meme-id")):
            self.ids.append(key)


def card_ids(html):
    cards = Cards()
    cards.feed(html)
    cards.close()
    keys = list(dict.fromkeys(cards.ids))
    count = re.search(r'已[经]?看过\s*[\d,]+\s*/\s*([\d,]+)', html)
    if not count:
        count = re.search(r'"initialData":\{"total":(\d+)', html.replace('\\"', '"'))
    if count and (total := int(count[1].replace(",", ""))) > len(keys):
        print(f"注意：网页仅载入 {len(keys)} / {total} 项。可在浏览器展开全部结果后保存网页，传入 HTML 文件。")
    if not keys:
        raise ValueError("没有找到图库卡片。请检查搜索条件，或使用具体的主题、搜索结果或详情页。")
    return keys


def site_selection(fetch, source, allow_local):
    if allow_local and source.lower().endswith((".htm", ".html")) and not source.startswith("https://"):
        return card_ids(Path(source).expanduser().read_text(encoding="utf-8")), False
    parts = urlsplit(source)
    if parts.scheme != "https" or parts.netloc.lower() != HUB:
        raise ValueError("请输入 https://naiwahub.com/ 下的公开页面链接")
    if detail := DETAIL.fullmatch(parts.path):
        return [detail[1]], True
    if parts.path != "/" and not re.match(r"^/(zh|en|ja)(/|$)", parts.path):
        raise ValueError("请提供奶蛙 Hub 的公开图库页面")
    return card_ids(fetch.get(source, page=True)[1]), False


def matches(asset, args):
    series = asset["series"]
    names = [series["id"], *series["label"].values()]
    moods = list(asset["mood"].values())
    tags = [tag for group in asset["tags"].values() for tag in group]
    for value, choices in ((args.series, names), (args.mood, moods), (args.tag, tags)):
        if value and value.casefold() not in {x.casefold() for x in choices}:
            return False
    fields = [asset["stableID"], *asset["title"].values(), *asset["description"].values(),
              *names, *moods, *tags]
    text = " ".join(fields).casefold()
    return all(word in text for word in args.query.casefold().split())


def select(fetch, args, *, allow_local=False):
    keys, single = site_selection(fetch, args.source, allow_local) if args.source else (None, False)
    data = json.loads(fetch.get(INDEX, limit_mb=32))
    if data.get("schemaVersion") != 1 or not isinstance(data.get("assets"), list):
        raise ValueError("公开素材索引结构已改变")
    assets = [a for a in data["assets"] if a["fileRole"] == "original" and not a.get("discoveryHidden")]
    if keys is not None:
        lookup = {a[key]: a for a in assets for key in ("stableID", "slug")}
        missing = [key for key in keys if key not in lookup]
        assets = [lookup[key] for key in keys if key in lookup]
        print(f"网页 {len(keys)} 项，匹配公开原件 {len(assets)} 项，未匹配 {len(missing)} 项。")
        if missing:
            print("未匹配编号（最多显示 10 个）", ", ".join(missing[:10]))
    else:
        print(f"正在检索公开索引中的 {len(assets)} 份原件，结果可能与实时站内搜索不同。")
    formats = args.formats or (FORMATS if single else ("jpg", "png"))
    for asset in assets:
        if asset["format"] not in formats or not matches(asset, args):
            continue
        if not args.formats and not single and asset["frames"] > 1:
            continue
        path = asset["file"]
        if not re.fullmatch(r"originals/[\w-]+/[\w-]+\.(jpg|png|gif|webp)", path, re.ASCII):
            raise ValueError("索引中包含无效的原件路径")
        detail = f'https://{HUB}/zh/memes/{asset["slug"]}'
        yield Candidate(BASE + path, detail, asset["title"]["zh"], asset)
