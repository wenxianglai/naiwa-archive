"""CDP 只观察当前页面。保留浏览器 HTTP 缓存，拒绝所有站外连接。"""

from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import CDPSession

THUMB = "/api/v1/memes/51/image"


def block(session: CDPSession, origin: str, fault: bool) -> None:
    # 旧版 Chromium 只认 urls。启动时的 resolver 规则另行封锁非本次主机或端口。
    session.send("Network.setBlockedURLs", {
        "urlPatterns": [
            *([{"urlPattern": origin + THUMB, "block": True}] if fault else []),
            {"urlPattern": origin + "/*", "block": False},
            {"urlPattern": "*://*:*/*", "block": True},
        ],
        "urls": ["https://*"] + ([origin + THUMB + "*"] if fault else []),
    })


@dataclass
class Request:
    kind: str
    status: int = 0
    cached: bool = False
    blocked: bool = False
    canceled: bool = False
    size: int = 0
    declared: int | None = None


class Traffic:
    def __init__(self, session: CDPSession, origin: str):
        self.origin = origin
        self.pending: dict[str, Request] = {}
        self.requests: list[Request] = []
        session.on("Network.requestWillBeSent", self.start)
        session.on("Network.requestServedFromCache", self.hit)
        session.on("Network.responseReceived", self.response)
        session.on("Network.dataReceived", self.chunk)
        session.on("Network.loadingFinished", self.finish)
        session.on("Network.loadingFailed", self.fail)
        session.send("Network.enable")

    def start(self, event: dict) -> None:
        url = event["request"]["url"]
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            return
        if url.startswith("https://fonts.googleapis.com/"):
            kind = "font"
        elif not url.startswith(self.origin + "/"):
            kind = "unexpected"
        elif parts.path == "/api/v1/me":
            kind = "guest"
        elif parts.path == THUMB:
            kind = "thumb"
        elif event["type"] == "Image":
            kind = "image"
        elif parts.path.startswith("/assets/"):
            kind = "asset"
        elif parts.path == "/api/v1/memes" and "ask" in parse_qs(parts.query):
            kind = "search"
        else:
            kind = "other"
        self.pending[event["requestId"]] = req = Request(kind)
        self.requests.append(req)

    def hit(self, event: dict) -> None:
        if req := self.pending.get(event["requestId"]):
            req.cached = True

    def response(self, event: dict) -> None:
        if req := self.pending.get(event["requestId"]):
            req.status = event["response"]["status"]
            req.cached = req.cached or event["response"].get("fromDiskCache", False)
            headers = {key.lower(): value for key, value in event["response"]["headers"].items()}
            if "content-length" in headers:
                req.declared = int(headers["content-length"])

    def chunk(self, event: dict) -> None:
        if req := self.pending.get(event["requestId"]):
            req.size += event["encodedDataLength"]

    def finish(self, event: dict) -> None:
        if req := self.pending.pop(event["requestId"], None):
            # 部分 Chromium 会将首块响应体计入 responseReceived，单加 dataReceived 可能漏计。
            if event["encodedDataLength"] == 0:
                req.size = 0
            elif req.status == 200 and req.declared is not None:
                req.size = req.declared

    def fail(self, event: dict) -> None:
        if req := self.pending.pop(event["requestId"], None):
            req.blocked = event.get("blockedReason") == "inspector"
            req.canceled = event.get("canceled", False)
            req.status = 0

    def summarize(self, warm: bool, fault: bool) -> dict[str, int]:
        if self.pending:
            raise RuntimeError("仍有未完成的请求")
        bad = [req for req in self.requests if req.status == 0 or req.status >= 400]
        fonts = sum(req.kind == "font" and req.blocked for req in bad)
        guest = sum(req.kind == "guest" and req.status == 401 for req in bad)
        injected = sum(req.kind == "thumb" and req.blocked for req in bad)
        canceled = sum(req.canceled and not req.blocked for req in bad)
        hits = sum(req.kind == "asset" and req.cached for req in self.requests)
        if any(req.kind == "unexpected" for req in self.requests):
            raise RuntimeError("出现计划外的外部请求")
        # A mobile build may skip remote fonts entirely. Every attempted fetch must be blocked.
        if (fonts != sum(req.kind == "font" for req in self.requests)
                or guest != 1 or injected != int(fault)
                or len(bad) != fonts + injected + canceled + guest):
            raise RuntimeError(f"请求异常，失败 {len(bad)}、匿名 {guest}、字体拦截 {fonts}、注入 {injected}、取消 {canceled}")
        if bool(hits) != warm or not any(r.kind == "search" and r.status == 200 for r in self.requests):
            raise RuntimeError("静态资源缓存状态或提交搜索请求与预期不符")
        image_bytes = sum(req.size for req in self.requests if req.kind in ("image", "thumb") and not req.cached)
        return {"requests": len(self.requests), "hits": hits, "bytes": image_bytes, "fonts": fonts,
                "failed": len(bad) - canceled, "canceled": canceled}
