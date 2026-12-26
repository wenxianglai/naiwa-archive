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
log = logging.getLogger("uvicorn.error")
# A local service. Never send what visitors type through a system proxy.
opener = build_opener(ProxyHandler({}))


class Finder:
    def __init__(self, url: str = ""):
        self.url = url.strip().rstrip("/")
        if self.url and (urlsplit(self.url).scheme not in {"http", "https"} or not urlsplit(self.url).hostname):
            raise ValueError("NAIWA_SEARCH_URL 必须是 http 或 https 地址")

    def __call__(self, text: str | None) -> list[str]:
        """File hashes of the fitting pictures, best first. Empty when nothing fits or nobody answers."""
        if not self.url or not text or (text.isascii() and text.isdecimal()):  # A number is an ID.
            return []
        try:
            with opener.open(f"{self.url}/search?{urlencode({'q': text, 'n': MOST})}", timeout=TIMEOUT) as response:
                found = [row.get("sha256") for row in json.load(response)["data"]]
        except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
            # Name the problem, never what the visitor typed.
            log.warning("搜索模型没有回答，这次只搜标签和系列：%s", type(exc).__name__)
            return []
        # Pictures that the model has no file for have no hash.
        known = [value for value in found if isinstance(value, str) and SHA256.fullmatch(value)]
        return list(dict.fromkeys(known))[:MOST]
