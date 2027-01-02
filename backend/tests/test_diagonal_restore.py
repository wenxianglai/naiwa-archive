import os
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from admin.restore import preview, read_preview
from app.database import PROJECT
from app.light_models import light_python
from PIL import Image, ImageChops, ImageDraw
from scripts.restore_images import LIGHT_FILES


@pytest.fixture
def missed_watermark(tmp_path, monkeypatch):
    directory = os.getenv("NAIWA_TEST_LIGHT_MODELS")
    if directory:
        python = light_python((PROJECT / directory).resolve())
    else:
        pytest.importorskip("cv2")
        python = ""
    models = tmp_path / "models"
    for name in LIGHT_FILES:
        path = models / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (models / "scripts/student_restore.py").write_text("""
import os
import numpy as np
from PIL import Image
def to_array(im): return np.asarray(im, np.float32) / 255
def to_image(a): return Image.fromarray(np.rint(a * 255).astype('uint8'))
class Restore:
    def __init__(self, library): pass
    def erase(self, x): return x, np.zeros(x.shape[:2])
    def look(self, x):
        if not os.getenv('TEST_REPAIR'):
            return x, np.zeros(x.shape[:2])
        return np.broadcast_to(np.float32([185, 52, 60]) / 255, x.shape), x[..., 1] - 0.22
    def grow(self, x, height, width): return x
""")
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", str(models))
    monkeypatch.setenv("NAIWA_RESTORE_PYTHON", python)
    monkeypatch.delenv("TEST_REPAIR", raising=False)


def sample(fragment):
    background = (185, 52, 60)
    picture = Image.new("RGB", (512, 512), background)
    pen = ImageDraw.Draw(picture)
    ink = (226, 153, 158)
    if fragment in ("oq", "horizontal"):
        for x in (219, 245):
            pen.ellipse((x, 246, x + 21, 267), outline=ink, width=4)
        pen.line((265, 246, 265, 276), fill=ink, width=4)
    if fragment == "m":
        for x in (388, 402, 416):
            pen.line((x, 252, x, 269), fill=ink, width=4)
        for x in (386, 400):
            pen.arc((x, 245, x + 17, 262), 180, 360, fill=ink, width=4)
    if fragment != "horizontal":
        picture = picture.rotate(-45, resample=Image.Resampling.BICUBIC, fillcolor=background)
    ImageDraw.Draw(picture).rectangle((28, 28, 50, 50), fill="white")
    raw = BytesIO()
    picture.save(raw, "PNG")
    return raw.getvalue()


@pytest.mark.parametrize("fragment", ["oq", "m", "horizontal", "blank"])
def test_diagonal_fragments_trigger_residual_warning_without_a_model_mask(tmp_path, missed_watermark, fragment):
    raw = sample(fragment)
    report = preview(tmp_path, raw)
    assert ("watermark" in report.issues) == (fragment in ("oq", "m"))
    if fragment in ("oq", "m"):
        assert report.residual_watermark is True


@pytest.mark.parametrize("fragment", ["oq", "m"])
def test_restore_only_changes_the_diagonal_letters(tmp_path, missed_watermark, monkeypatch, fragment):
    monkeypatch.setenv("TEST_REPAIR", "1")
    raw = sample(fragment)
    report = preview(tmp_path, raw)
    assert "watermark" in report.issues and report.restored
    result = read_preview(tmp_path, sha256(raw).hexdigest(), report.restored)
    with Image.open(BytesIO(result)) as saved, Image.open(BytesIO(sample("blank"))) as expected:
        assert saved.getpixel((38, 38)) == (255, 255, 255)
        assert max(ImageChops.difference(saved, expected).tobytes()) < 20
    assert report.residual_watermark is False


@pytest.mark.parametrize("size,part", [((504, 481), "full"), ((1081, 1082), "tail"), ((504, 487), "alpha")])
def test_native_size_watermark_and_partial_output(tmp_path, missed_watermark, size, part):
    # 用独立的白色叠印过程合成有真值的样本，覆盖奇偶边长和仅透明度藏字。
    from scripts import restore_images
    stencil = Path(restore_images.__file__).with_name("diagonal_opacity.png")
    with Image.open(stencil) as image:
        ink = image.getchannel(0)
    w, h = size
    pos = ((w + 1) // 2 - 64, (h + 1) // 2 - 65)
    if part == "tail":
        ink.paste(0, (0, 0, 88, 128))
    color = (255, 255, 255, 0) if part == "alpha" else (125, 125, 125, 255)
    blank = Image.new("RGBA", size, color)
    ImageDraw.Draw(blank).rectangle((0, 0, 95, 80), fill="red")
    sample = blank.copy()
    sample.paste((255, 255, 255, 255), pos + (pos[0] + 128, pos[1] + 128), ink)
    data = BytesIO()
    sample.save(data, "PNG")
    raw = data.getvalue()
    report = preview(tmp_path, raw)
    assert report.restored is not None
    assert report.unchanged is (part == "tail")
    output = read_preview(tmp_path, sha256(raw).hexdigest(), report.restored)
    with Image.open(BytesIO(output)) as restored:
        assert restored.size == (size if part == "tail" else (w * 4, h * 4))
        assert restored.getpixel((30, 30)) == (255, 0, 0, 255)
        if part == "tail":
            assert restored.tobytes() == sample.tobytes()
            assert report.residual_watermark is True
            return
        expected = blank.resize(restored.size, Image.Resampling.LANCZOS)
        if part == "alpha":
            assert restored.getchannel("A").tobytes() == expected.getchannel("A").tobytes()
        expected_rgb = blank.convert("RGB").resize(restored.size, Image.Resampling.LANCZOS)
        assert max(ImageChops.difference(restored.convert("RGB"), expected_rgb).tobytes()) < 10
    assert report.residual_watermark is False


def test_translucent_background_survives_alpha_repair():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from scripts import restore_diagonal as diagonal

    original = Image.new("L", (512, 512), 32)
    with Image.open(Path(diagonal.__file__).with_name("diagonal_opacity.png")) as image:
        original.paste(255, (192, 191, 320, 319), image.getchannel(0))
    alpha = np.asarray(original, np.float32) / 255
    assert diagonal.locate(alpha) == 1 and diagonal.complete(alpha)
    assert np.max(abs(diagonal.remove_alpha(alpha) * 255 - 32)) < 1.5


def test_unsafe_footer_with_center_mark_cannot_escape_by_resizing(tmp_path, missed_watermark):
    pytest.importorskip("cv2")
    from scripts import restore_diagonal, restore_footer

    sample = Image.new("RGB", (1080, 1080), (115, 115, 115))
    with Image.open(Path(restore_diagonal.__file__).with_name("diagonal_opacity.png")) as ink:
        sample.paste("white", (476, 475, 604, 603), ink.getchannel(0))
    letters = Image.fromarray((restore_footer._letters() * 255).astype("uint8"))
    sample.paste("white", (918, 1066, 1080, 1080), letters)
    ImageDraw.Draw(sample).rectangle((990, 1050, 993, 1057), fill="white")
    data = BytesIO()
    sample.save(data, "PNG")
    raw = data.getvalue()
    report = preview(tmp_path, raw)
    assert set(report.issues) == {"watermark", "unclear"}
    assert report.restored is not None
    output = read_preview(tmp_path, sha256(raw).hexdigest(), report.restored)
    with Image.open(BytesIO(output)) as saved:
        assert saved.size == sample.size
        assert saved.tobytes() == sample.tobytes()
    assert report.residual_watermark is True


@pytest.mark.parametrize("scale", [1, 2])
def test_partial_alpha_is_not_amplified_or_lost_on_resize(tmp_path, missed_watermark, scale):
    from scripts import restore_images
    with Image.open(Path(restore_images.__file__).with_name("diagonal_opacity.png")) as image:
        ink = image.getchannel(0)
    if scale == 1:
        ink.paste(0, (0, 0, 99, 128))
    side = 128 * scale
    ink = ink.resize((side, side))
    sample = Image.new("RGBA", (800, 800), (255, 255, 255, 128))
    x, y = 400 - 64 * scale, 400 - 65 * scale
    sample.paste((255, 255, 255, 255), (x, y, x + side, y + side), ink)
    data = BytesIO()
    sample.save(data, "PNG")
    raw = data.getvalue()
    report = preview(tmp_path, raw)
    assert "watermark" in report.issues
    assert report.restored is not None
    output = read_preview(tmp_path, sha256(raw).hexdigest(), report.restored)
    with Image.open(BytesIO(output)) as result:
        assert result.size == sample.size
        assert result.tobytes() == sample.tobytes()
    assert report.residual_watermark is True
