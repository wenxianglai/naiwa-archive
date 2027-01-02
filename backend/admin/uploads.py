"""Bound GIF uploads before FastAPI would buffer the entire request body."""
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException, Request

from app.services.gif import is_gif, read_media
from app.services.media import GIF_MAX_BYTES

STATIC_SUFFIXES = {".jpg", ".jpeg", ".png"}
PICTURE_SUFFIXES = STATIC_SUFFIXES | {".gif"}
OTHER_FORMATS = {
    ".webp", ".bmp", ".tif", ".tiff", ".avif", ".apng", ".heic", ".heif", ".svg", ".jfif", ".ico",
    ".mp4", ".m4v", ".mov", ".webm", ".avi", ".mkv", ".mpg", ".mpeg", ".wmv", ".flv", ".3gp", ".ogv",
}


def check_format(raw: bytes, name: str, mime: str = "") -> None:
    """Keep legacy static sniffing and unnamed files. Never silently cross the GIF boundary."""
    suffix = Path(name).suffix.lower()
    if is_gif(raw):
        if suffix in STATIC_SUFFIXES or suffix in OTHER_FORMATS or mime not in ("", "application/octet-stream", "image/gif"):
            raise ValueError("文件内容为 GIF，与文件扩展名或 Content-Type 不符")
    elif suffix == ".gif" or mime == "image/gif":
        raise ValueError("文件内容不是 GIF，请检查扩展名和 Content-Type")


async def archive_upload(request: Request) -> bytes:
    name = request.query_params.get("name", "")
    mime = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    limited = Path(name).suffix.lower() == ".gif" or mime == "image/gif"
    body = BytesIO()
    async for chunk in request.stream():
        size = body.tell()
        if not limited and size < 6 <= size + len(chunk):
            limited = is_gif(body.getvalue() + chunk[:6 - size])
        if limited and size + len(chunk) > GIF_MAX_BYTES:
            raise HTTPException(413, "GIF 不能超过 10 MiB")
        body.write(chunk)
    raw = body.getvalue()
    try:
        check_format(raw, name, mime)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return raw


def read_picture(path: Path) -> bytes:
    # Small existing JPEG/PNG files keep the normal read path. Sniff every larger file,
    # including unknown extensions and GIF files renamed outside the uploader.
    gif = path.suffix.lower() == ".gif"
    if not gif and path.stat().st_size <= GIF_MAX_BYTES:
        return path.read_bytes()
    with path.open("rb") as stream:
        return read_media(stream, gif=gif)
