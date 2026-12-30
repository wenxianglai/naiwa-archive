"""Bound public JSON writes and binary image uploads before FastAPI parses them."""
import json
from urllib.parse import unquote_to_bytes

from fastapi.routing import APIRoute
from starlette.datastructures import Headers, QueryParams
from starlette.responses import JSONResponse
from starlette.types import Message, Receive, Scope, Send

from app.schemas.archive import Failure
from app.services.accounts import MAX_AVATAR_BYTES

RATE_LIMIT: dict[int | str, dict[str, object]] = {
    429: {"model": Failure, "description": "请求过于频繁", "headers": {
        "Retry-After": {"description": "建议等待的秒数", "schema": {"type": "integer", "minimum": 1}},
    }},
}

MAX_BODY = 32 * 1024
MAX_QUERY = 16 * 1024
MAX_SUBMISSION_BYTES = 5 * 1024 * 1024


def _flat_object(pairs: list[tuple[str, object]]) -> dict:
    # Account requests only accept scalar fields. Reject duplicate names and
    # nested values rather than letting different decoders choose different data.
    result: dict[str, object] = {}
    for name, value in pairs:
        if name in result or isinstance(value, (dict, list)):
            raise ValueError
        name.encode("utf-8")
        if isinstance(value, str):
            value.encode("utf-8")
        result[name] = value
    return result


def _bad_constant(_: str) -> None:
    raise ValueError


def _invalid(status: int = 422, *, upload: str = "") -> JSONResponse:
    messages = {400: "请求体需要 UTF-8 编码", 413: "请求体不能超过 32 KiB",
                415: "请使用 application/json", 422: "请求参数不合法"}
    if upload:
        messages.update({413: f"{upload}图片不能超过 5 MB", 415: "请使用 application/octet-stream"})
    return JSONResponse({"error": {"code": "INVALID_ARGUMENT", "message": messages[status]}}, status)


class PublicRoute(APIRoute):
    """Apply limits only to matched public operations, preserving 404 and 405 responses."""

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.methods and scope["method"] not in self.methods:
            await super().handle(scope, receive, send)
            return
        raw_query = scope["query_string"]
        if len(raw_query) > MAX_QUERY:
            await _invalid()(scope, receive, send)
            return
        try:
            unquote_to_bytes(raw_query).decode("utf-8")
        except UnicodeDecodeError:
            await _invalid()(scope, receive, send)
            return
        seen = set()
        for key, value in QueryParams(raw_query).multi_items():
            if ("\x00" in key or "\x00" in value or
                    (key in seen and key not in {"tag", "exclude_tag"})):
                await _invalid()(scope, receive, send)
                return
            seen.add(key)

        if scope["method"] not in ("POST", "PUT", "PATCH", "DELETE"):
            await super().handle(scope, receive, send)
            return
        headers = Headers(scope=scope)
        types = headers.getlist("content-type")
        avatar = self.path == "/api/v1/me/avatar" and scope["method"] == "PUT"
        if avatar and not scope["app"].state.allow_custom_avatar:
            await JSONResponse({"error": {"code": "FORBIDDEN", "message": "未开启自定义头像上传"}}, 403)(scope, receive, send)
            return
        upload = ""
        limit = MAX_BODY
        if avatar:
            upload, limit = "头像", MAX_AVATAR_BYTES
        elif self.path == "/api/v1/me/submissions" and scope["method"] == "POST":
            upload, limit = "投稿", MAX_SUBMISSION_BYTES
        media_type = "application/octet-stream" if upload else "application/json"
        valid_type = len(types) == 1 and types[0].partition(";")[0].strip().lower() == media_type
        lengths = headers.getlist("content-length")
        if lengths:
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
                await _invalid()(scope, receive, send)
                return
            if len(lengths[0]) > 19 or int(lengths[0]) > limit:
                await _invalid(413, upload=upload)(scope, receive, send)
                return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                await _invalid(413, upload=upload)(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        if (body or self.body_field is not None or types) and not valid_type:
            await _invalid(415, upload=upload)(scope, receive, send)
            return
        if body and not upload:
            try:
                payload = json.loads(body.decode("utf-8"), object_pairs_hook=_flat_object,
                                     parse_constant=_bad_constant)
                no_fields = self.body_field is None
                if not isinstance(payload, dict) or (no_fields and payload):
                    raise ValueError
            except UnicodeDecodeError:
                await _invalid(400)(scope, receive, send)
                return
            except (ValueError, RecursionError):
                await _invalid()(scope, receive, send)
                return

        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await super().handle(scope, replay, send)
