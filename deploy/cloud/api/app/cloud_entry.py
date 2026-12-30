"""头像备份只接受带时效签名的内网请求，不支持目录列表。"""

import hashlib
import hmac
import os
import re
import time
from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import FileResponse, Response

PREFIX = "/_archive_backup/"
VALID = re.compile(r"(user_avatars/[1-9][0-9]*-[0-9a-f]{32}|avatars/[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,200})\.png")


class Avatars:
    def __init__(self, app, root, secret, service):
        if not re.fullmatch("[a-z0-9-]+", service):
            raise ValueError("invalid API service")
        self.host = service + ".railway.internal:8000"
        self.app = app
        self.root = Path(root).resolve()
        self.secret = secret.encode()
        if len(self.secret) < 48:
            raise ValueError("missing backup credential")

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith(PREFIX):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        stamp = headers.get("x-timestamp", "")
        signature = headers.get("x-auth", "")
        name = path[len(PREFIX) :]
        response = Response(status_code=404, headers={"cache-control": "no-store"})
        if (
            scope["method"] == "GET"
            and headers.getlist("host") == [self.host]
            and not scope["query_string"]
            and re.fullmatch(r"[0-9]{10}", stamp)
            and abs(time.time() - int(stamp)) < 60
            and re.fullmatch(r"[a-f0-9]{64}", signature)
            and hmac.compare_digest(
                signature, hmac.new(self.secret, (stamp + "\n" + path).encode(), hashlib.sha256).hexdigest()
            )
        ):
            if name == "ready":
                response = Response(status_code=204, headers={"cache-control": "no-store"})
            elif VALID.fullmatch(name):
                src = self.root / name
                if src.resolve() == src and src.is_file() and src.stat().st_size <= 8 * 1024**2:
                    response = FileResponse(
                        src, media_type="image/png", headers={"cache-control": "no-store"}
                    )
        return await response(scope, receive, send)


def create_app():
    from app.production import create_production

    return Avatars(
        create_production(),
        os.environ["NAIWA_STORAGE"],
        os.environ["AVATAR_BACKUP_KEY"],
        os.environ["AVATAR_API_SERVICE"],
    )
