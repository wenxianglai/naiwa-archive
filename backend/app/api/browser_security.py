"""Browser policy for the public FastAPI application, including local development."""
import re
from ipaddress import IPv6Address
from urllib.parse import urlsplit

from fastapi import Request, Response

from app.database import setting

_LOCAL_HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", re.I | re.ASCII)
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_DEFAULT = ",".join(f"http://{host}:{port}" for host in ("127.0.0.1", "localhost")
                    for port in (3000, 5173, 8000))
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _origin(value: str) -> str:
    parsed = urlsplit(value)
    host = parsed.hostname
    if not host or not value.isascii() or not parsed.netloc or parsed.port == 0:
        raise ValueError
    if parsed.scheme != "https" and not (parsed.scheme == "http" and host in LOOPBACK):
        raise ValueError
    if ":" in host:
        if "%" in host:
            raise ValueError
        host = f"[{IPv6Address(host)}]"
    elif len(host) > 253 or not all(_LABEL.fullmatch(label) for label in host.split(".")):
        raise ValueError
    # Require the browser's serialized Origin. No credentials, paths or default ports.
    default = 443 if parsed.scheme == "https" else 80
    port = f":{parsed.port}" if parsed.port not in (None, default) else ""
    if value != f"{parsed.scheme}://{host}{port}":
        raise ValueError
    return value


def allowed_origins() -> set[str]:
    try:
        origins = {_origin(value.strip()) for value in setting("NAIWA_ORIGINS", _DEFAULT).split(",")}
    except ValueError:
        raise ValueError("NAIWA_ORIGINS 只接受完整的 HTTPS Origin 或本机 HTTP Origin") from None
    if len({urlsplit(origin).scheme for origin in origins}) != 1:
        raise ValueError("NAIWA_ORIGINS 不能混用 HTTP 和 HTTPS")
    return origins


def denied(request: Request, origins: set[str], public: bool) -> str | None:
    if public:
        if request.scope["scheme"] != "https":
            return "请使用 HTTPS"
    else:
        hosts = request.headers.getlist("host")
        if (not request.client or request.client.host not in LOOPBACK
                or len(hosts) != 1 or not _LOCAL_HOST.fullmatch(hosts[0])):
            return "开发模式仅限本机访问"

    sources = request.headers.getlist("origin")
    if len(sources) > 1:
        return "请求来源不允许"
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if sources:
            if sources[0] not in origins:
                return "请求来源不允许"
        elif public or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"]):
            return "请求来源不允许"
    return None


def protect(response: Response, *, public_https: bool, docs: bool = False) -> Response:
    headers = response.headers
    headers["Cache-Control"] = "private, no-store"
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "no-referrer"
    headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not docs:
        headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    if public_https:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return response
