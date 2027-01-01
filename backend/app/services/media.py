"""Archive media facts and the one mapping from a requested size to a stored object."""
from dataclasses import dataclass
from typing import Literal

from PIL import Image

from app.schemas.archive import Size

Extension = Literal["jpg", "png", "gif"]
MIME = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif"}
GIF_MAX_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class DecodedImage:
    """Caller owns image. For GIF this is the validated first frame on the full canvas."""
    extension: Extension
    image: Image.Image
    frame_count: int = 1
    duration_ms: int | None = None


@dataclass(frozen=True)
class MediaFile:
    size: Size
    extension: Extension

    @property
    def mime(self) -> str:
        return MIME[self.extension]


def media_name(owner: int, version: str | None, extension: Extension) -> str:
    suffix = f"-{version}" if version else ""
    return f"{owner}{suffix}.{extension}"


def resolve_media(extension: Extension, width: int, height: int, size: Size) -> MediaFile:
    if size != "original":
        if extension == "gif":
            return MediaFile(size, "png")
        if max(width, height) <= int(size):
            return MediaFile("original", extension)
    return MediaFile(size, extension)
