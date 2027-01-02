from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from scripts.restore_detail import enhance


def test_jpeg_pixel_art_keeps_every_step_without_smoothing():
    art = Image.new("RGB", (103, 79), "white")
    pen = ImageDraw.Draw(art)
    for i in range(12):
        pen.rectangle((3 + 6 * i, 4 + 4 * i, 9 + 6 * i, 10 + 4 * i), fill="black")
    data = BytesIO()
    art.save(data, "JPEG", quality=85)
    with Image.open(data) as saved:
        rgb = saved.convert("RGB")
    size = (rgb.width * 4, rgb.height * 4)
    result = enhance(rgb, None, *size)
    assert result.size == size and result.mode == "RGB"
    assert result.tobytes() == rgb.resize(size, Image.Resampling.NEAREST).tobytes()


def test_model_cannot_erase_snow_reflections_or_fine_stripes():
    rgb = Image.new("RGB", (1400, 180), (96, 96, 96))
    pen = ImageDraw.Draw(rgb)
    for y in range(32, 118, 2):
        pen.line((400, y, 600, y), fill=(106, 106, 106))
    pen.point((284, 67), fill="white")
    pen.ellipse((32, 36, 48, 52), fill="black")
    pen.point((39, 43), fill="white")

    def smooth(source, height, width):
        assert source.shape[1] == 1024
        return np.full((height, width, 3), 96 / 255, np.float32)

    def stripes(image):
        return np.diff(np.asarray(image, np.int16)[50:160, 725, 0])

    size = (2048, 263)
    base = rgb.resize(size, Image.Resampling.LANCZOS)
    result = enhance(rgb, SimpleNamespace(grow=smooth), *size)
    assert result.size == size and result.mode == "RGB"
    before, after = stripes(base), stripes(result)
    assert np.abs(before).mean() > 4
    assert (after[before > 0] >= before[before > 0]).all()
    assert (after[before < 0] <= before[before < 0]).all()
    for x, y in ((284, 67), (39, 43)):
        point = round(x * size[0] / rgb.width), round(y * size[1] / rgb.height)
        before_pixel, after_pixel = base.getpixel(point), result.getpixel(point)
        assert isinstance(before_pixel, tuple) and isinstance(after_pixel, tuple)
        assert after_pixel[0] >= before_pixel[0] > 150


def test_agreeing_model_sharpens_without_tinting_or_changing_flat_areas():
    rgb = Image.new("RGB", (72, 48), (80, 90, 100))
    ImageDraw.Draw(rgb).rectangle((36, 0, 71, 47), fill=(150, 160, 170))

    def sharpen(source, height, width):
        prediction = np.zeros((height, width, 3), np.float32)
        prediction[:, width // 2:] = (1, 1, .8)
        return prediction

    size = (288, 192)
    result = enhance(rgb, SimpleNamespace(grow=sharpen), *size)
    base = rgb.resize(size, Image.Resampling.LANCZOS)
    changes = np.asarray(result, np.int16) - np.asarray(base, np.int16)
    assert not changes[:, :40].any() and not changes[:, -40:].any()
    assert -8 <= changes.min() < 0 < changes.max() <= 8
    assert (changes == changes[..., :1]).all()
