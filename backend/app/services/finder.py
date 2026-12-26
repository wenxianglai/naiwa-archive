"""Optional client of the search model (scripts/search.py serve in naiwa-yolo-model).

The model reads what a visitor typed and names the pictures that fit, best first. It knows
pictures by the SHA-256 of the original file. It is only an addition: when it is not set up,
does not answer or answers nonsense, the archive searches labels as before.
"""
import json
import logging
import re
from http.client import HTTPException
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

MOST = 100  # Pictures taken from one answer.
TIMEOUT = 1.5  # Seconds. A usual answer takes less than 0.1.
SHA256 = re.compile(r"[0-9a-f]{64}")
SPARE = 24  # Suggestions asked for. Some find only pictures that the archive does not have.
SOON = 0.5  # Suggestions that come later than this are of no use: the visitor has typed on.
log = logging.getLogger("uvicorn.error")
# A local service. Never send what visitors type through a system proxy.
opener = build_opener(ProxyHandler({}))


def hashes(values: list) -> list[str]:
    return list(dict.fromkeys(v for v in values if isinstance(v, str) and SHA256.fullmatch(v)))


class Finder:
    def __init__(self, url: str = ""):
        self.url = url.strip().rstrip("/")
        if self.url and (urlsplit(self.url).scheme not in {"http", "https"} or not urlsplit(self.url).hostname):
            raise ValueError("NAIWA_SEARCH_URL 必须是 http 或 https 地址")

    def ask(self, path: str, text: str | None, timeout: float, **more) -> list[dict]:
        if not self.url or not text or (text.isascii() and text.isdecimal()):  # A number is an ID.
            return []
        try:
            with opener.open(f"{self.url}/{path}?{urlencode({'q': text, **more})}", timeout=timeout) as response:
                rows = json.load(response)["data"]
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise TypeError
            return rows
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
            # Name the problem, never what the visitor typed.
            log.warning("搜索模型没有回答，这次只看名称、标签和系列：%s", type(exc).__name__)
            return []

    def __call__(self, text: str | None) -> list[str]:
        """File hashes of the fitting pictures, best first. Empty when nothing fits or nobody answers."""
        # Pictures that the model has no file for have no hash.
        return hashes([row.get("sha256") for row in self.ask("search", text, TIMEOUT, n=MOST)])[:MOST]

    def suggest(self, text: str) -> list[tuple[str, list[str]]]:
        """What the visitor is probably typing, likeliest first, each with some of the pictures that it finds."""
        rows = self.ask("suggest", text, SOON, n=SPARE)
        return [(row["text"], hashes(row["sha256"])) for row in rows
                if isinstance(row.get("text"), str) and isinstance(row.get("sha256"), list)]
