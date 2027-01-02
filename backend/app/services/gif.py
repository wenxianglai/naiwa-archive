"""Bounded decoding for administrator-imported GIFs. Only keep the first canvas."""
from collections.abc import Iterator
from io import BytesIO
import math
from pathlib import Path
from stat import S_ISREG
from struct import error as StructError, unpack, unpack_from
from threading import BoundedSemaphore
from typing import BinaryIO

from PIL import Image

from app.services.media import GIF_MAX_BYTES, DecodedImage

MAX_SIDE = 1920
MAX_FRAMES = 300
MAX_DURATION_MS = 30_000
MAX_PIXELS = 100_000_000
_DECODERS = BoundedSemaphore(2)
_INVALID = "GIF 文件损坏或截断"
_TOO_LARGE = "GIF 文件超过 10 MiB"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
_BAD_COVER = "GIF 封面必须是尺寸正确的完整静态 PNG"
_COVER_ERRORS = (OSError, SyntaxError, StructError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning)


class GifTooLarge(ValueError):
    """The byte limit was exceeded before decoding, including during a bounded read."""


def is_gif(raw: bytes) -> bool:
    return raw.startswith((b"GIF87a", b"GIF89a"))


def preview_dimensions(width: int, height: int, limit: int) -> tuple[int, int]:
    """Match Pillow thumbnail's nearest aspect ratio, including ties and no upscaling."""
    if max(width, height) <= limit:
        return width, height
    aspect = width / height
    if width <= height:
        short = limit * aspect
        candidates = ((max(1, math.floor(short)), limit), (math.ceil(short), limit))
    else:
        short = limit / aspect
        candidates = ((limit, max(1, math.floor(short))), (limit, math.ceil(short)))
    return min(candidates, key=lambda size: abs(aspect - size[0] / size[1]))


def _cover_header(stream: BinaryIO, width: int, height: int, limit: int, *, verify: bool) -> None:
    length = stream.seek(0, 2)
    if (min(width, height, limit) < 1 or max(width, height) > MAX_SIDE
            or not len(_PNG_END) <= length <= GIF_MAX_BYTES):
        raise ValueError(_BAD_COVER)
    stream.seek(-len(_PNG_END), 2)
    if stream.read(len(_PNG_END)) != _PNG_END:
        raise ValueError(_BAD_COVER)
    stream.seek(0)
    with Image.open(stream, formats=("PNG",)) as image:
        # APNG can have only one frame, so is_animated alone is insufficient.
        if image.size != preview_dimensions(width, height, limit) or image.get_format_mimetype() != "image/png":
            raise ValueError(_BAD_COVER)
        if verify:
            image.verify()


def check_cover_file(path: Path, width: int, height: int, limit: int) -> bool:
    """Lightweight response guard. Read the PNG header and terminator without decoding pixels."""
    try:
        if path.parent.is_symlink() or not S_ISREG(path.lstat().st_mode):
            return False
        with path.open("rb") as stream:
            _cover_header(stream, width, height, limit, verify=False)
        return True
    except _COVER_ERRORS:
        return False


def validate_cover(raw: bytes, width: int, height: int, limit: int) -> None:
    """Also verify checksums and decode the actual pixels before publishing or restoring."""
    try:
        _cover_header(BytesIO(raw), width, height, limit, verify=True)
        with Image.open(BytesIO(raw), formats=("PNG",)) as image:
            image.load()
    except _COVER_ERRORS as exc:
        raise ValueError(_BAD_COVER) from exc


def read_media(stream: BinaryIO, *, gif: bool = False) -> bytes:
    """Detect GIF even under a different name. Cap known GIFs even with a bad header."""
    header = b""
    while len(header) < 6:
        chunk = stream.read(6 - len(header))
        if not chunk:
            return header
        header += chunk
    if not gif and not is_gif(header):
        return header + stream.read()
    data = BytesIO(header)
    data.seek(len(header))
    while data.tell() <= GIF_MAX_BYTES:
        chunk = stream.read(min(65536, GIF_MAX_BYTES + 1 - data.tell()))
        if not chunk:
            return data.getvalue()
        data.write(chunk)
    raise GifTooLarge(_TOO_LARGE)


def _blocks(stream: BytesIO) -> Iterator[bytes]:
    while length := stream.read(1)[0]:
        block = stream.read(length)
        if len(block) != length:
            raise ValueError(_INVALID)
        yield block


def _skip_extension(stream: BytesIO, label: bytes) -> None:
    # Application and Plain Text extensions have fixed-size headers, followed
    # by sub-blocks. Skip those and comments without joining unbounded data.
    blocks = _blocks(stream)
    if label in (b"\xff", b"\x01"):
        header_size = 11 if label == b"\xff" else 12
        if len(next(blocks, b"")) != header_size:
            raise ValueError(_INVALID)
    for _ in blocks:
        pass


def _check_data(stream: BytesIO, pixels: int, colors: int) -> None:
    # Pillow can stop once it has enough pixels, even if the last code is missing.
    # Track LZW entry lengths only, never expand strings or store a pixel history.
    bits = stream.read(1)[0]
    if not 2 <= bits <= 8:
        raise ValueError(_INVALID)
    clear = 1 << bits
    end = clear + 1
    lengths = [1] * 4096
    previous = buffer = available = 0
    width, slot = bits + 1, end + 1
    ended = False
    for block in _blocks(stream):
        for byte in block:
            if ended:
                raise ValueError(_INVALID)
            buffer |= byte << available
            available += 8
            while available >= width:
                code = buffer & ((1 << width) - 1)
                buffer >>= width
                available -= width
                if code == end:
                    ended = True
                    break
                if code == clear:
                    width, slot, previous = bits + 1, end + 1, 0
                    continue
                if colors <= code < clear or code > slot or (code == slot and not previous):
                    raise ValueError(_INVALID)
                if previous and slot < 4096:
                    lengths[slot] = previous + 1
                    slot += 1
                    if slot == 1 << width and width < 12:
                        width += 1
                previous = lengths[code]
                pixels -= previous
                if pixels < 0:
                    raise ValueError(_INVALID)
    if not ended or pixels:
        raise ValueError(_INVALID)


def _palette_size(flags: int) -> int:
    return 2 << (flags & 7) if flags & 128 else 0


def _cover(picture: Image.Image, header: bytes, x: int, y: int, w: int, h: int) -> Image.Image:
    cover = picture.convert("RGBA")
    background = header[11]
    if (w, h) != picture.size and "transparency" not in picture.info and background < _palette_size(header[10]):
        # Pillow pads an opaque partial first frame with index 0.
        offset = 13 + background * 3
        color = tuple(header[offset:offset + 3]) + (255,)
        with cover.crop((x, y, x + w, y + h)) as part:
            cover.paste(color, (0, 0, *picture.size))
            cover.paste(part, (x, y))
    return cover


def _decode(raw: bytes) -> DecodedImage:
    width, height, flags = unpack_from("<HHB", raw, 6)
    if not width or not height:
        raise ValueError(_INVALID)
    if max(width, height) > MAX_SIDE:
        raise ValueError(f"GIF 长边超过 {MAX_SIDE} 像素")
    area = width * height
    if Image.MAX_IMAGE_PIXELS is not None and area > Image.MAX_IMAGE_PIXELS:
        raise ValueError("GIF 超过解压安全限制")
    colors = _palette_size(flags)
    header = raw[:13 + 3 * colors]
    stream = BytesIO(raw)
    stream.seek(len(header))
    count = duration = 0
    control = b""
    cover = None
    try:
        while (marker := stream.read(1)) != b";":
            if marker == b"!":
                label = stream.read(1)
                if label == b"\xf9":
                    if control:
                        raise ValueError(_INVALID)
                    control = stream.read(6)
                    if len(control) != 6 or control[0] != 4 or control[-1] != 0 or control[1] & 0xe0:
                        raise ValueError(_INVALID)
                    duration += int.from_bytes(control[2:4], "little") * 10
                    if duration > MAX_DURATION_MS:
                        raise ValueError(f"GIF 单轮时长超过 {MAX_DURATION_MS} 毫秒")
                else:
                    _skip_extension(stream, label)
                    # Plain Text is a graphic rendering block. Its declared delay
                    # counts, but its transparency never applies to the next image.
                    if label == b"\x01":
                        control = b""
                continue
            if marker != b",":
                raise ValueError(_INVALID)
            count += 1
            if count > MAX_FRAMES:
                raise ValueError(f"GIF 帧数超过 {MAX_FRAMES}")
            if count * area > MAX_PIXELS:
                raise ValueError(f"GIF 累计解码像素超过 {MAX_PIXELS}")
            start = stream.tell() - 1
            x, y, w, h, packed = unpack("<HHHHB", stream.read(9))
            if not w or not h or x + w > width or y + h > height:
                raise ValueError(_INVALID)
            local = _palette_size(packed)
            stream.seek(3 * local, 1)
            _check_data(stream, w * h, local or colors)

            # Decode one validated frame at a time. Pillow's seek() treats a bad
            # tail as EOF and can expand the canvas for out-of-bounds rectangles.
            with BytesIO() as frame:
                frame.write(header)
                if control:
                    frame.write(b"!\xf9" + control)
                frame.write(memoryview(raw)[start:stream.tell()])
                frame.write(b";")
                with Image.open(frame, formats=("GIF",)) as picture:
                    picture.load()
                    if cover is None:
                        cover = _cover(picture, header, x, y, w, h)
            control = b""
        if cover is None or control or stream.tell() != len(raw):
            raise ValueError(_INVALID)
        return DecodedImage("gif", cover, count, duration)
    except BaseException:
        if cover is not None:
            cover.close()
        raise


def decode_gif(raw: bytes) -> DecodedImage:
    """Validate all frames. The caller owns the returned RGBA image and the original bytes."""
    if len(raw) > GIF_MAX_BYTES:
        raise GifTooLarge(_TOO_LARGE)
    if not is_gif(raw):
        raise ValueError(_INVALID)
    with _DECODERS:
        try:
            return _decode(raw)
        except (OSError, IndexError, StructError, Image.DecompressionBombError) as exc:
            raise ValueError(_INVALID) from exc
