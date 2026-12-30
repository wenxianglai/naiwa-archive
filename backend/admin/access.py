"""供本机 cloudflared 使用的管理入口。每个请求均验证应用专属 Access 令牌。"""
from importlib import import_module
import os
import re

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from admin.server import create_app
from app.database import database, storage_root

HOST = "admin.naiwa-archive.com"
ORIGIN = "https://" + HOST


class Access:
    def __init__(self, app: ASGIApp, team: str, audience: str, email: str):
        if not re.fullmatch(r"[a-z0-9-]+", team) or not re.fullmatch("[0-9a-f]{64}", audience):
            raise ValueError("请核对 Cloudflare Access 的团队和应用标识")
        emails = [item.strip().casefold() for item in email.split(",")]
        if any(not re.fullmatch(r"[^\s@*,]+@[^\s@*,]+", item) for item in emails):
            raise ValueError("必须逐个指定完整的管理员邮箱，用英文逗号分隔")
        self.app = app
        self.issuer = f"https://{team}.cloudflareaccess.com"
        self.audience = audience
        self.emails = frozenset(emails)
        self.jwt = import_module("jwt")
        self.keys = self.jwt.PyJWKClient(self.issuer + "/cdn-cgi/access/certs", timeout=5)

    def accepts(self, token: str) -> bool:
        try:
            key = self.keys.get_signing_key_from_jwt(token)
            claims = self.jwt.decode(token, key.key, algorithms=["RS256"], audience=self.audience,
                                     issuer=self.issuer, options={"require": ["exp", "iss", "aud", "email", "sub"]})
            return isinstance(claims["email"], str) and claims["email"].casefold() in self.emails
        except (self.jwt.PyJWTError, ValueError, OSError, TypeError):
            return False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        tokens = headers.getlist("cf-access-jwt-assertion")
        if (headers.getlist("host") != [HOST] or len(tokens) != 1 or len(tokens[0]) > 16384
                or (scope["method"] not in ("GET", "HEAD") and headers.getlist("origin") != [ORIGIN])
                or not await run_in_threadpool(self.accepts, tokens[0])):
            await PlainTextResponse("需要通过管理端登录", 403, headers={"Cache-Control": "no-store"})(scope, receive, send)
            return
        # 验证公网来源后再交给仅接受回环地址的后台，保留原有写操作校验。
        internal = [(k, v) for k, v in scope["headers"] if k not in
                    {b"host", b"origin", b"cookie", b"authorization", b"cf-access-jwt-assertion"}]
        internal.extend([(b"host", b"127.0.0.1"), (b"origin", b"http://127.0.0.1")])
        await self.app(dict(scope, scheme="http", headers=internal), receive, send)


def create_portal() -> ASGIApp:
    engine = database()
    if (os.environ.get("NAIWA_PRODUCTION") != "1" or
            (engine.url.username or "").split(".")[0] != "naiwa_admin"
            or engine.url.query.get("sslmode") != "verify-full"):
        raise RuntimeError("管理端需要独立的生产账号和可信的数据库证书")
    root = storage_root()
    inbox = root / "inbox"
    inbox.mkdir(exist_ok=True, parents=True)
    return Access(create_app(root, engine=engine, inbox=inbox, cloud=True), os.environ["NAIWA_ACCESS_TEAM"],
                  os.environ["NAIWA_ACCESS_AUD"], os.environ["NAIWA_ACCESS_EMAIL"])
