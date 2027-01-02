from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from struct import pack
from threading import Barrier, Event

from PIL import GifImagePlugin, Image
import pytest

from app.services import gif
from app.services.ingest import preview
from tests.gif_samples import gif_bytes


@pytest.mark.parametrize("loop", [None, 0, 3])
@pytest.mark.parametrize("size", [(200, 200), (800, 400)])
def test_transparent_animation_and_static_previews(monkeypatch, loop, size):
    raw = gif_bytes(size, loop=loop, delay=80)
    digest = sha256(raw).digest()
    monkeypatch.setattr(GifImagePlugin.GifImageFile, "n_frames",
                        property(lambda _: pytest.fail("must not scan frame count")))
    decoded = gif.decode_gif(raw)
    assert (decoded.extension, decoded.frame_count, decoded.duration_ms) == ("gif", 2, 160)
    with decoded.image as cover:
        assert cover.size == size and cover.mode == "RGBA"
        for limit in (320, 640):
            png = preview(cover, "png", limit)
            with Image.open(BytesIO(png)) as picture:
                assert picture.format == "PNG" and not getattr(picture, "is_animated", False)
                assert picture.size == (size if size[0] < limit else (limit, limit // 2))
                assert picture.getpixel((0, 0)) == (0, 0, 0, 0)
                assert picture.getpixel((picture.width // 3, picture.height // 3)) == (40, 180, 0, 255)
    assert sha256(raw).digest() == digest


@pytest.mark.parametrize("transparent", [False, True])
def test_partial_first_frame_on_larger_canvas(transparent):
    raw = bytearray(gif_bytes((4, 4), frames=1, loop=None, delay=0))
    raw[6:10] = pack("<HH", 12, 10)
    raw[11] = 2  # opaque background differs from palette index zero
    control = raw.index(b"!\xf9")
    if not transparent:
        del raw[control:control + 8]  # no graphic control or delay in this GIF87a
        raw[:6] = b"GIF87a"
    start = raw.index(b",", control) + 1
    raw[start:start + 4] = pack("<HH", 3, 5)
    decoded = gif.decode_gif(bytes(raw))
    assert (decoded.extension, decoded.frame_count, decoded.duration_ms) == ("gif", 1, 0)
    with decoded.image as cover:
        assert cover.size == (12, 10)
        assert cover.getpixel((4, 6)) == (40, 180, 0, 255)
        assert cover.getpixel((0, 0)) == ((0, 0, 0, 0) if transparent else (250, 130, 100, 255))


@pytest.mark.parametrize("image_control", [False, True])
def test_plain_text_consumes_only_its_own_graphics_control(image_control):
    raw = gif_bytes((16, 16), frames=1, loop=None, delay=80)
    start = raw.index(b"!\xf9")
    # Text has its own 30 ms delay and transparency index 1 (opaque green in the image).
    control = b"!\xf9\x04\x01\x03\x00\x01\x00"
    grid = pack("<HHHHBBBB", 0, 0, 16, 16, 8, 8, 1, 0)
    text = b"!\x01\x0c" + grid + b"\x02Hi\x00"
    comment = b"!\xfe\x01X\x00"
    raster = (raw[start:start + 8] if image_control else b"") + comment + raw[start + 8:]
    decoded = gif.decode_gif(raw[:start] + control + text + raster)
    assert (decoded.frame_count, decoded.duration_ms) == (1, 110 if image_control else 30)
    with decoded.image as cover:
        assert cover.getpixel((4, 4)) == (40, 180, 0, 255)
        assert cover.getpixel((0, 0)) == (0, 0, 0, 0 if image_control else 255)


def test_malformed_plain_text_header_is_rejected():
    raw = gif_bytes((16, 16), frames=1)
    start = raw.index(b"!\xf9")
    with pytest.raises(ValueError, match="损坏"):
        gif.decode_gif(raw[:start] + b"!\x01\x01a\x01X\x00" + raw[start:])


def test_interlaced_palette_and_lzw_dictionary_resets():
    import random

    data = BytesIO()
    pixels = random.Random(987).randbytes(128 * 128)
    with Image.frombytes("L", (128, 128), pixels) as picture:
        picture.save(data, "GIF", interlace=True)
    with gif.decode_gif(data.getvalue()).image as cover:
        assert cover.convert("L").tobytes() == pixels


def test_defaults_and_duration_without_loops():
    assert (gif.GIF_MAX_BYTES, gif.MAX_SIDE, gif.MAX_FRAMES, gif.MAX_DURATION_MS, gif.MAX_PIXELS) == (
        10 * 1024 * 1024, 1920, 300, 30_000, 100_000_000)
    raw = gif_bytes((4, 4), frames=300, delay=100, loop=25)
    decoded = gif.decode_gif(raw)
    decoded.image.close()
    assert (decoded.frame_count, decoded.duration_ms) == (300, 30_000)
    with pytest.raises(ValueError, match="帧数"):
        gif.decode_gif(gif_bytes((4, 4), frames=301, delay=0))
    with pytest.raises(ValueError, match="时长"):
        gif.decode_gif(gif_bytes((4, 4), frames=1, delay=30_010))


@pytest.mark.parametrize("name, exact, message, loaded", [
    ("GIF_MAX_BYTES", None, "MiB", 0),
    ("MAX_SIDE", 10, "长边", 0),
    ("MAX_FRAMES", 2, "帧数", 1),
    ("MAX_DURATION_MS", 160, "时长", 1),
    ("MAX_PIXELS", 200, "像素", 1),  # second rectangle is just 4x4
])
def test_limit_before_decoding_one_unit_over(monkeypatch, name, exact, message, loaded):
    raw = gif_bytes((10, 10))
    exact = exact or len(raw)
    monkeypatch.setattr(gif, name, exact)
    gif.decode_gif(raw).image.close()
    monkeypatch.setattr(gif, name, exact - 1)
    opened = []
    original = Image.open

    def track(*args, **kwargs):
        opened.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(Image, "open", track)
    with pytest.raises(ValueError, match=message):
        gif.decode_gif(raw)
    assert len(opened) == loaded


def test_keep_pillow_decompression_limit(monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 99)
    with pytest.raises(ValueError, match="解压"):
        gif.decode_gif(gif_bytes((10, 10)))


def test_late_bad_frame_and_container_damage():
    raw = gif_bytes((10, 10))
    control = raw.rindex(b"!\xf9")
    start = control + 8
    assert raw[start] == ord(",")
    # Final image has a local palette, one LZW sub-block, terminator, trailer.
    palette = 3 * (2 << (raw[start + 9] & 7))
    code_size = start + 10 + palette
    block = code_size + 1
    assert block + 1 + raw[block] == len(raw) - 2
    missing_end_code = raw[:block] + bytes([raw[block] - 1]) + raw[block + 1:-3] + b"\x00;"
    for bad in (
        b"", b"\x89PNG\r\n\x1a\n", b"GIF89a", raw[:control] + b"!", raw[:-1], raw + b"junk",
        raw[:-2] + b";", raw[:-4] + b"\x00;", raw[:start] + b";", missing_end_code,
        raw[:control] + b"!\xff\x02ab\x00" + raw[control:], raw[:start] + raw[control:],
        raw[:control + 2] + b"\x01" + raw[control + 3:],
        raw[:start + 1] + pack("<H", 65535) + raw[start + 3:],
        raw[:code_size] + b"\xff" + raw[block:],
        raw[:block + 1] + b"\xff\xff" + raw[block + 3:],
        raw[:block] + b"\x03\x00\x03\x02\x00;",  # LZW clear, early end, no pixels
    ):
        with pytest.raises(ValueError, match="损坏"):
            gif.decode_gif(bad)


class ShortReads(BytesIO):
    def read(self, size=-1):
        return super().read(min(3, size) if size >= 0 else size)


def test_read_limit_from_content_or_known_gif(monkeypatch):
    raw = gif_bytes((10, 10))
    monkeypatch.setattr(gif, "GIF_MAX_BYTES", len(raw))
    assert gif.read_media(ShortReads(raw)) == raw
    assert gif.read_media(ShortReads(b"abc")) == b"abc"
    other = b"\xff\xd8" + raw * 2
    assert gif.read_media(ShortReads(other)) == other
    with pytest.raises(gif.GifTooLarge, match="MiB"):
        gif.decode_gif(raw + b";")
    for stream, known in [(ShortReads(raw * 2), False), (BytesIO(other), True)]:
        with pytest.raises(gif.GifTooLarge, match="MiB"):
            gif.read_media(stream, gif=known)
        assert stream.tell() == len(raw) + 1


def test_limited_concurrent_decoders(monkeypatch):
    ready, release = Barrier(3), Event()
    decode = gif._decode

    def blocked(raw):
        ready.wait(timeout=5)
        assert release.wait(timeout=5)
        return decode(raw)

    monkeypatch.setattr(gif, "_decode", blocked)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(gif.decode_gif, gif_bytes((4, 4))) for _ in range(2)]
        ready.wait(timeout=5)
        try:
            assert not gif._DECODERS.acquire(blocking=False)
        finally:
            release.set()
        for future in futures:
            future.result().image.close()
