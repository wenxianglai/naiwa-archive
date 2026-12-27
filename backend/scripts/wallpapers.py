"""固定版本的奶蛙壁纸索引。原图下载时再次核对字节数和 SHA-256。"""
import json
import re
from pathlib import Path
from urllib.parse import quote

from scripts.naiwahub import Candidate, matches

REPO = "Nailong-Studio/NaiWa-Wallpaper"
REVISION = "9956f5555b63c643c56f14cfa60f3f5521b7149d"
BASE = f"https://raw.githubusercontent.com/{REPO}/{REVISION}/desktop/assets/wallpapers/"
INDEX = Path(__file__).with_name("wallpapers.jsonl")
CATEGORIES = {"desktop": "横屏", "vertical": "竖屏", "square": "方形", "poses": "姿势", "4k": "4K"}


def select(search):
    with INDEX.open(encoding="utf-8") as rows:
        for line in rows:
            row = json.loads(line)
            name = row["file"]
            if not re.fullmatch(r"[\w（）-]+(?:\.\d+s)?\.webp", name):
                raise ValueError("壁纸索引中的文件名无效")
            asset = {
                **row, "title": {"zh": row["title"]}, "stableID": name.removesuffix(".webp"),
                "series": {"id": "nai-wa", "label": {"zh": "奶蛙", "en": "Naiwa"}},
                "tags": {"zh": ["壁纸", "奶蛙壁纸", CATEGORIES[row["category"]]]},
                "mood": {}, "description": {}, "format": "webp", "frames": 1,
                "rightsUnknown": True, "repository": REPO, "revision": REVISION,
            }
            if matches(asset, search):
                path = quote(name)
                page = f"https://github.com/{REPO}/blob/{REVISION}/desktop/assets/wallpapers/{path}"
                yield Candidate(BASE + path, page, row["title"], asset)
