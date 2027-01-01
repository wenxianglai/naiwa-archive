from io import BytesIO
from struct import pack
from unittest.mock import patch
from zlib import crc32

from PIL import Image
import pytest

from app.services.gif import check_cover_file, validate_cover
from app.services.ingest import preview
from tests.gif_samples import gif_bytes


def single_frame_apng(size=(200, 200)):
    # Pillow automatically omits animation chunks when saving just one frame.
    def chunk(kind, data):
        return pack(">I", len(data)) + kind + data + pack(">I", crc32(kind + data))

    with Image.new("RGBA", size) as image:
        png = preview(image, "png", 320)
    start = png.index(b"IDAT") - 4
    control = chunk(b"acTL", pack(">II", 1, 0))
    frame = chunk(b"fcTL", pack(">IIIIIHHBB", 0, *size, 0, 0, 1, 10, 0, 0))
    return png[:start] + control + frame + png[start:]


def test_cover_must_be_complete_static_png_even_for_single_frame_apng():
    apng = single_frame_apng()
    with Image.open(BytesIO(apng)) as image:
        assert image.get_format_mimetype() == "image/apng" and not getattr(image, "is_animated", False)
    with Image.new("RGBA", (200, 200)) as image:
        png = preview(image, "png", 320)
    validate_cover(png, 200, 200, 320)
    for invalid in (gif_bytes(), apng, png[:-1], png[:-15] + b"bad" + png[-12:]):
        with pytest.raises(ValueError):
            validate_cover(invalid, 200, 200, 320)
    with pytest.raises(ValueError):
        validate_cover(png, 199, 200, 320)


@pytest.mark.parametrize("size", [(200, 200), (1920, 1), (499, 1000), (1001, 500)])
def test_cover_dimensions_match_real_preview(size: tuple[int, int]):
    with Image.new("RGBA", size) as image:
        for limit in (320, 640):
            validate_cover(preview(image, "png", limit), *size, limit)


def test_cover_file_guard_checks_png_without_decoding(tmp_path):
    path = tmp_path / "1.png"
    with Image.new("RGBA", (200, 200)) as image:
        png = preview(image, "png", 320)
    assert not check_cover_file(path, 200, 200, 320)
    for invalid in (gif_bytes(), single_frame_apng(), png[:-1]):
        path.write_bytes(invalid)
        assert not check_cover_file(path, 200, 200, 320)
    path.write_bytes(png)
    with patch("PIL.PngImagePlugin.PngImageFile.load", side_effect=AssertionError):
        assert check_cover_file(path, 200, 200, 320)
        assert not check_cover_file(path, 200, 199, 320)
    link = tmp_path / "link.png"
    try:
        link.symlink_to(path)
    except OSError:
        return  # Windows developers may lack permission to create symlinks.
    assert not check_cover_file(link, 200, 200, 320)
