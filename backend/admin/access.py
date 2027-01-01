"""供本机 cloudflared 使用的管理入口。每个请求均验证应用专属 Access 令牌。"""
from hmac import compare_digest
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
    def __init__(self, app: ASGIApp, team: str, audience: str, email: str, *,
                 model_operator: str = "", worker_key: str = ""):
        if not re.fullmatch(r"[a-z0-9-]+", team) or not re.fullmatch("[0-9a-f]{64}", audience):
            raise ValueError("请核对 Cloudflare Access 的团队和应用标识")
        emails = [item.strip().casefold() for item in email.split(",")]
        if any(not re.fullmatch(r"[^\s@*,]+@[^\s@*,]+", item) for item in emails):
            raise ValueError("必须逐个指定完整的管理员邮箱，用英文逗号分隔")
        self.app = app
        self.issuer = f"https://{team}.cloudflareaccess.com"
        self.audience = audience
        self.emails = frozenset(emails)
        # 部分配置或操作员不在管理员名单时，保留普通审核，关闭模型写入。
        self.model_operator = model_operator.strip().casefold()
        self.worker_key = worker_key if re.fullmatch("[0-9a-f]{64}", worker_key) else ""
        self.jwt = import_module("jwt")
        self.keys = self.jwt.PyJWKClient(self.issuer + "/cdn-cgi/access/certs", timeout=5)

    def verified_email(self, token: str) -> str | None:
        try:
            key = self.keys.get_signing_key_from_jwt(token)
            claims = self.jwt.decode(token, key.key, algorithms=["RS256"], audience=self.audience,
                                     issuer=self.issuer, options={"require": ["exp", "iss", "aud", "email", "sub"]})
            email = claims["email"]
            if isinstance(email, str) and email.casefold() in self.emails:
                return email.casefold()
        except (self.jwt.PyJWTError, ValueError, OSError, TypeError):
            pass
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        tokens = headers.getlist("cf-access-jwt-assertion")
        if (headers.getlist("host") != [HOST] or len(tokens) != 1 or len(tokens[0]) > 16384
                or (scope["method"] not in ("GET", "HEAD") and headers.getlist("origin") != [ORIGIN])
                or not (email := await run_in_threadpool(self.verified_email, tokens[0]))):
            await PlainTextResponse("需要通过管理端登录", 403, headers={"Cache-Control": "no-store"})(scope, receive, send)
            return
        # 权限只来自已验证的 JWT 和设备密钥。下游只得到权限标记，不传递身份和凭据。
        operator = bool(self.worker_key) and email == self.model_operator
        keys = headers.getlist("x-naiwa-model-key")
        worker = (operator and len(keys) == 1 and keys[0].isascii()
                  and compare_digest(keys[0], self.worker_key))
        state = dict(scope.get("state", {}), model_operator=operator, model_worker=worker)
        # 验证公网来源后再交给仅接受回环地址的后台，保留原有写操作校验。
        internal = [(k, v) for k, v in scope["headers"] if k not in
                    {b"host", b"origin", b"cookie", b"authorization", b"cf-access-jwt-assertion",
                     b"cf-access-authenticated-user-email", b"cf-access-token", b"x-naiwa-model-key"}]
        internal.extend([(b"host", b"127.0.0.1"), (b"origin", b"http://127.0.0.1")])
        await self.app(dict(scope, scheme="http", headers=internal, state=state), receive, send)


def create_portal() -> ASGIApp:
    engine = database()
    if (os.environ.get("NAIWA_PRODUCTION") != "1" or
            (engine.url.username or "").split(".")[0] != "naiwa_admin"
            or engine.url.query.get("sslmode") != "verify-full"):
        raise RuntimeError("管理端需要独立的生产账号和可信的数据库证书")
    root = storage_root()
    inbox = root / "inbox"
    inbox.mkdir(exist_ok=True, parents=True)
    # 管理进程还可能启动其他工具。设备密钥只交给 Access，避免子进程继承。
    worker_key = os.environ.pop("NAIWA_MODEL_WORKER_KEY", "")
    return Access(create_app(root, engine=engine, inbox=inbox, cloud=True), os.environ["NAIWA_ACCESS_TEAM"],
                  os.environ["NAIWA_ACCESS_AUD"], os.environ["NAIWA_ACCESS_EMAIL"],
                  model_operator=os.environ.get("NAIWA_MODEL_OPERATOR_EMAIL", ""),
                  worker_key=worker_key)
