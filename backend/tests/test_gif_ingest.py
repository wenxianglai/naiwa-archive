from hashlib import sha256
from io import BytesIO

from PIL import Image
import pytest

from app.services.ingest import decode, prepare
from tests.gif_samples import gif_bytes
from tests.test_ingest import sample


@pytest.mark.parametrize("size, frames", [((200, 200), 2), ((800, 400), 1)])
def test_archive_prepares_both_static_covers(size, frames):
    raw = gif_bytes(size=size, frames=frames)
    item, files = prepare(raw, sha256(raw).hexdigest())
    assert (item.width, item.height) == size
    assert item.extension == "gif" and item.file_size == len(raw)
    assert (item.frame_count, item.duration_ms) == (frames, frames * 80)
    assert set(files) == {"original", "320", "640"}
    assert files["original"] == raw
    for limit in (320, 640):
        with Image.open(BytesIO(files[str(limit)])) as cover:
            assert cover.format == "PNG" and getattr(cover, "n_frames", 1) == 1
            assert "acTL" not in cover.info
            assert cover.size == (size if size[0] < limit else (limit, limit // 2))
            assert cover.mode == "RGBA"
            assert cover.getpixel((0, 0)) == (0, 0, 0, 0)
            assert cover.getpixel((cover.width // 3, cover.height // 3)) == (40, 180, 0, 255)


@pytest.mark.parametrize("raw", [gif_bytes(), gif_bytes(frames=1)])
def test_static_decoder_stays_static(raw):
    with pytest.raises(Image.UnidentifiedImageError):
        decode(raw)


def test_small_static_still_reuses_original():
    raw = sample()
    item, files = prepare(raw, sha256(raw).hexdigest())
    assert (item.frame_count, item.duration_ms) == (1, None)
    assert files == {"original": raw}
