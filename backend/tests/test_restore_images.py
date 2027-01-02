import json
import sys
from hashlib import sha256
from io import StringIO
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFilter

from scripts import restore_images


def test_watermark_needs_visible_change_inside_the_mask():
    torch = pytest.importorskip("torch")
    image = torch.zeros(1, 3, 100, 100)
    mask = torch.zeros(1, 1, 100, 100)
    mask[:, :, :5, :20] = 1
    assert not restore_images.has_watermark(image, image + 1 / 255, mask)
    assert restore_images.has_watermark(image, image + 12 / 255, mask)
    center = mask.roll(50, dims=2)
    assert not restore_images.has_watermark(image, image + 12 / 255, center)
    assert not restore_images.has_watermark(image, image + mask, center)
    assert restore_images.has_watermark(image, image + center, center)
    specks = torch.zeros_like(mask)
    specks[:, :, 2:8, 2:8] = 1
    specks[:, :, 2:8, 80:86] = 1
    assert not restore_images.has_watermark(image, image + specks, specks)


def test_verification_detects_broken_strokes_without_widening_the_erase_mask():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    mask = np.zeros((512, 512), np.float32)
    mask[-18:-8, 304:312] = 1
    mask[-28:-18, 408:416] = 1
    preview = np.indices(mask.shape)[1][..., None] % 2
    assert not restore_images.visible_strokes(mask, mask * .5)
    assert restore_images.visible_strokes(mask, mask * (2 / 255), preview=preview)
    assert not restore_images.visible_strokes(mask, mask / 255, preview=preview)
    middle = np.roll(mask, 256, axis=0)
    assert not restore_images.visible_strokes(middle, middle * .1, preview=preview)
    assert restore_images.visible_strokes(middle, middle * .5, preview=preview)


def test_saved_preview_rechecks_fragments_that_would_not_trigger_erasure(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    for name in restore_images.LIGHT_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()

    def predict(pixels):
        mask = np.zeros(pixels.shape[:2], np.float32)
        mask[-15:-7, 60:67] = 1
        mask[-15:-7, 91:98] = 1
        return pixels - mask[..., None] * .03, mask

    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setitem(sys.modules, "student_restore", SimpleNamespace(
        Restore=lambda library: SimpleNamespace(erase=predict),
        to_array=lambda image: np.asarray(image, np.float32) / 255, to_image=Image.fromarray))
    erase, _ = restore_images.load_light(tmp_path)
    path = tmp_path / "preview.png"
    image = Image.new("RGB", (320, 320), "#999999")
    image.save(path)
    assert not restore_images.residual_watermark(path, erase)
    ImageDraw.Draw(image).line((61, 305, 61, 312), fill="#bbbbbb")
    image.save(path)
    assert erase(image) is None
    assert restore_images.residual_watermark(path, erase)


@pytest.mark.parametrize(("row", "color", "marked"), [
    (0, 254, False),
    (0, 240, True),
    (32, 240, False),
    (32, 0, True),
])
def test_light_checks_visible_strokes_and_preserves_alpha(tmp_path, monkeypatch, run, row, color, marked):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    for file in restore_images.LIGHT_FILES:
        (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / file).touch()

    class Restore:
        def __init__(self, *, library):
            assert library is None

        def erase(self, rgb):
            mask = np.zeros(rgb.shape[:2])
            mask[row:row + 5, :20] = 1
            clean = rgb.copy()
            clean[mask > 0] = color / 255
            return clean, mask

        def grow(self, rgb, height, width):
            return np.broadcast_to(rgb[row, 0], (height, width, 3))

    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setitem(sys.modules, "student_restore", SimpleNamespace(
        Restore=Restore, to_array=lambda image: np.asarray(image, np.float32) / 255,
        to_image=lambda rgb: Image.fromarray(np.rint(rgb * 255).astype(np.uint8)),
    ))
    source = tmp_path / "待审.png"
    Image.new("RGBA", (96, 64), (255, 255, 255, 123)).save(source)
    digest = sha256(source.read_bytes()).hexdigest()
    args = ["--light", "--models", str(tmp_path)]
    assert run(source, *args) == 0
    out = tmp_path / "out"
    report = json.loads((out / f"{digest}.json").read_bytes())
    assert report["version"] == 4
    assert report["issues"] == (["watermark", "unclear"] if marked else ["unclear"])
    with Image.open(out / f"{digest}.png") as result:
        # 这条掩膜没有足够的字形证据。保留原图，复检必须再次提示。
        assert result.size == ((96, 64) if marked else (384, 256))
        assert result.getpixel((0, row)) == (255, 255, 255, 123)
        assert result.getpixel((result.width - 1, result.height - 1)) == (255, 255, 255, 123)
    assert report["residual_watermark"] is marked
    assert run(source, *args, "--scan-only") == 0
    assert json.loads((out / f"{digest}.json").read_bytes()) == report
    (out / "scenes.json").write_text(json.dumps({digest: {"scene": "erase"}}))
    assert run(source, *args) == 0
    with Image.open(out / f"{digest}.png") as result:
        assert result.size == (96, 64)
        assert result.getpixel((0, row)) == (color,) * 3 + (123,)
    assert sha256(source.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("output", [".restore", ".restore/light", ".restore/light-v7", ".restore/light-v8", ".restore/light-v9", ".restore/light-v10"])
@pytest.mark.parametrize(("scene", "issues"), [("keep", []), ("enhance", ["unclear"])])
def test_light_offline_scan_uses_shared_reviews(tmp_path, monkeypatch, output, scene, issues):
    source = tmp_path / "待审.png"
    digest = picture(source, 128)
    folder = tmp_path / ".restore"
    folder.mkdir()
    review = {"scene": scene}
    (folder / "scenes.json").write_text(json.dumps({digest: review}))
    monkeypatch.setattr(sys, "argv", ["restore_images.py", "--source", str(source), "--light",
                                      "--out", str(tmp_path / output), "--scan-only"])

    def unexpected_erase(rgb):
        pytest.fail("manual keep/enhance must not erase")

    monkeypatch.setattr(restore_images, "load_light", lambda _: (unexpected_erase, None))
    assert restore_images.main() == 0
    report = json.loads((folder / "light-v10" / f"{digest}.json").read_bytes())
    assert report == {"version": 4, "review": review, "issues": issues}
    assert not list(folder.rglob("*.png"))


@pytest.mark.parametrize("output", [".restore/light", ".restore/light-v7", ".restore/light-v8", ".restore/light-v9", ".restore/light-v10"])
def test_legacy_scan_cannot_write_light_report(tmp_path, monkeypatch, output):
    source = tmp_path / "待审.png"
    picture(source)
    out = tmp_path / output
    monkeypatch.setattr(sys, "argv", ["restore_images.py", "--source", str(source), "--out", str(out)])
    with pytest.raises(SystemExit):
        restore_images.main()
    assert not out.exists()


def test_dithered_small_frame_needs_enhancement():
    frame = Image.new("L", (320, 240))
    frame.putdata([110 + 20 * ((x + y) % 2) for y in range(240) for x in range(320)])
    assert restore_images.unclear(frame)


def picture(path, side=512, *, blurred=False):
    image = Image.new("RGBA", (side, side), "white")
    draw = ImageDraw.Draw(image)
    for x in range(0, side, 16):
        draw.line((x, 0, x, side), fill="black", width=8)
    if blurred:
        image = image.filter(ImageFilter.GaussianBlur(7))
    image.putalpha(123)
    image.save(path)
    return sha256(path.read_bytes()).hexdigest()


@pytest.fixture()
def run(monkeypatch, tmp_path):
    def invoke(source, *options, mark=False):
        def erase(image, *, reviewed=False):
            if mark:
                clean = image.copy()
                clean.paste("red", (0, 0, 8, 8))
                return clean
            return None

        def enlarge(image):
            return image.resize((image.width * 2, image.height * 2))

        monkeypatch.setattr(restore_images, "load", lambda _: (erase, enlarge))
        monkeypatch.setattr(sys, "argv", ["restore_images.py", "--source", str(source),
                                          "--out", str(tmp_path / "out"), *options])
        return restore_images.main()

    return invoke


@pytest.mark.parametrize(("side", "blurred", "issues"), [
    (512, False, []),
    (512, False, ["watermark"]),
    (256, False, ["unclear"]),
    (1024, True, ["unclear"]),
    (256, False, ["watermark", "unclear"]),
])
def test_only_restore_detected_issues(tmp_path, run, side, blurred, issues):
    path = tmp_path / "原图.png"
    digest = picture(path, side, blurred=blurred)
    marked = "watermark" in issues
    assert run(path, mark=marked) == 0
    assert sha256(path.read_bytes()).hexdigest() == digest
    out = tmp_path / "out"
    report = json.loads((out / f"{digest}.json").read_text())
    assert report["issues"] == issues
    preview = out / f"{digest}.png"
    assert preview.exists() == bool(issues)
    if issues:
        assert report["restored"] == sha256(preview.read_bytes()).hexdigest()
        with Image.open(preview) as result:
            assert result.size == (side * (2 if "unclear" in issues else 1),) * 2
            assert result.getchannel("A").getextrema() == (123, 123)
            assert (result.getpixel((0, 0)) == (255, 0, 0, 123)) == marked


@pytest.mark.parametrize("scan_only", [False, True])
def test_sharp_watermark_does_not_hide_blur(tmp_path, scan_only):
    path = tmp_path / "marked.png"
    picture(path, blurred=True)
    with Image.open(path) as source:
        clean = source.convert("RGB")
    marked = clean.copy()
    draw = ImageDraw.Draw(marked)
    for x in range(330, 480, 5):
        draw.line((x, 470, x, 490), fill="black", width=2)
    marked.save(path)
    raw = path.read_bytes()
    scene = restore_images.process(raw, tmp_path, lambda _: clean, lambda im: im.resize((1024, 1024)), scan_only)
    assert scene == "both"
    png = tmp_path / f"{sha256(raw).hexdigest()}.png"
    if scan_only:
        assert not png.exists()
    else:
        with Image.open(png) as preview:
            assert preview.size == (1024, 1024)
            assert preview.getpixel((660, 960)) == clean.getpixel((330, 480))


def test_rescan_preserves_only_matching_verified_previews(tmp_path, run):
    path = tmp_path / "a.png"
    digest = picture(path, 200)
    assert run(path) == 0
    report = tmp_path / "out" / f"{digest}.json"
    preview = report.with_suffix(".png")
    expected = sha256(preview.read_bytes()).hexdigest()
    assert run(path, "--scan-only") == 0
    assert json.loads(report.read_text()).get("restored") == expected
    assert run(path, "--scan-only", mark=True) == 0
    assert "restored" not in json.loads(report.read_text())
    assert run(path) == 0
    preview.write_bytes(b"changed")
    assert run(path, "--scan-only") == 0
    assert "restored" not in json.loads(report.read_text())


def test_scan_respects_limit_and_keeps_existing_preview(tmp_path, run):
    digest = picture(tmp_path / "a.png", 200)
    picture(tmp_path / "b.png")
    out = tmp_path / "out"
    assert run(tmp_path, "--limit", "1", "--scan-only") == 0
    assert list(out.iterdir()) == [out / f"{digest}.json"]
    preview = out / f"{digest}.png"
    preview.write_bytes(b"previous")
    assert run(tmp_path, "--scan-only") == 0
    assert preview.read_bytes() == b"previous"
    assert len(list(out.glob("*.json"))) == 2


def test_invisible_stripes_do_not_make_a_sticker_sharp(tmp_path, run):
    path = tmp_path / "透明.png"
    picture(path)
    with Image.open(path) as image:
        image.putalpha(0)
        ImageDraw.Draw(image).ellipse((200, 200, 312, 312), fill=(245, 245, 245, 180))
        image.save(path)
    assert run(path) == 0
    digest = sha256(path.read_bytes()).hexdigest()
    with Image.open(tmp_path / "out" / f"{digest}.png") as result:
        assert result.size == (1024, 1024)
        assert result.getpixel((512, 512)) == (245, 245, 245, 180)


def test_invalid_picture_fails_without_stopping_batch(tmp_path, run):
    invalid = tmp_path / "bad.jpg"
    invalid.write_bytes(b"")
    assert run(invalid) == 1
    digest = picture(tmp_path / "good.png", 120)
    assert run(tmp_path) == 1
    assert (tmp_path / "out" / f"{digest}.png").is_file()


def test_worker_skips_changed_files_and_reuses_one_model(tmp_path, monkeypatch, capsys):
    path = tmp_path / "待审.png"
    digest = picture(path, 256)
    queue = StringIO("".join(json.dumps([str(path), expected]) + "\n" for expected in ["wrong", digest, digest]))
    monkeypatch.setattr(sys, "stdin", queue)
    monkeypatch.setattr(sys, "argv", ["restore_images.py", "--worker", "--out", str(tmp_path / "out")])
    models = iter([(lambda image: None, lambda image: image)])
    monkeypatch.setattr(restore_images, "load", lambda _: next(models))
    assert restore_images.main() == 0
    assert capsys.readouterr().out.splitlines() == [
        "failed",
        "stage:detecting",
        "stage:enhancing",
        "stage:saving",
        "enhance",
        "stage:detecting",
        "stage:enhancing",
        "stage:saving",
        "enhance",
    ]
    assert (tmp_path / "out" / f"{digest}.png").is_file()


def test_refuse_output_beside_originals(tmp_path, run):
    folder = tmp_path / "out"
    folder.mkdir()
    path = folder / "a.png"
    digest = picture(path)
    for source in (folder, path):
        with pytest.raises(SystemExit):
            run(source)
    assert sha256(path.read_bytes()).hexdigest() == digest


def test_reviews_follow_content_and_limit_erasing_to_inset(tmp_path, run):
    path = tmp_path / "original.png"
    digest = picture(path, 256)
    out = tmp_path / "out"
    out.mkdir()
    reviews = out / "scenes.json"
    reviews.write_text(json.dumps({digest: {"scene": "keep"}}))
    assert run(path, mark=True) == 0
    report = out / f"{digest}.json"
    assert json.loads(report.read_bytes())["issues"] == []
    assert not report.with_suffix(".png").exists()
    reviews.write_text(json.dumps({digest: {"scene": "enhance"}}))
    assert run(path, mark=True) == 0
    assert json.loads(report.read_bytes())["issues"] == ["unclear"]
    with Image.open(report.with_suffix(".png")) as preview:
        assert preview.size == (512, 512)
        assert preview.convert("RGB").getpixel((1, 1)) == (0, 0, 0)
    box = [32, 32, 230, 230]
    review = {"scene": "both", "box": box}
    reviews.write_text(json.dumps({digest: review}))
    path = path.rename(tmp_path / "renamed.png")
    assert run(path, mark=True) == 0
    assert json.loads(report.read_bytes())["review"] == review
    with Image.open(report.with_suffix(".png")) as preview:
        assert preview.size == (512, 512)
        assert preview.convert("RGB").getpixel((1, 1)) == (0, 0, 0)
        assert preview.convert("RGB").getpixel((68, 68)) == (255, 0, 0)
    box[0] = 40
    reviews.write_text(json.dumps({digest: review}))
    assert run(path, "--scan-only", mark=True) == 0
    assert "restored" not in json.loads(report.read_bytes())
    assert run(path) == 1
    changed = picture(path, 512)
    assert run(path) == 0
    assert json.loads((out / f"{changed}.json").read_bytes())["issues"] == []


@pytest.mark.parametrize("review", [
    {"scene": "erase", "box": [0, 0, 999, 999]},
    {"scene": "both", "box": [0, 0, 20, 20]},
    {"scene": "unknown"},
    {"scene": "keep", "box": [0, 0, 128, 128]},
    {"scene": "enhance", "fill": [[0, 0, 4, 4]]},
    {"scene": "erase", "fill": [[True, 0, 4, 4]]},
    {"scene": "erase", "fill": [[0, 0, 20, 0]]},
    {"scene": "erase", "fill": [[0, 0, 256, 256]]},
    {"scene": "erase", "box": [32, 32, 100, 100], "fill": [[30, 32, 40, 40]]},
    {"scene": "both", "fill": [[0, 0, 4, 4]] * 9},
])
def test_invalid_review_does_not_fall_back_to_auto(tmp_path, run, review):
    path = tmp_path / "original.png"
    digest = picture(path)
    (tmp_path / "scenes.json").write_text(json.dumps({digest: review}))
    assert run(path, "--review-dir", str(tmp_path), mark=True) == 1
    assert not (tmp_path / "out" / f"{digest}.json").exists()


def test_fill_residual_inside_inset_before_enlarging(tmp_path):
    pytest.importorskip("cv2")
    image = Image.new("RGB", (128, 128), "white")
    image.paste("blue", (40, 40, 49, 49))
    image.paste("black", (10, 10, 15, 15))
    path = tmp_path / "sample.png"
    image.save(path)
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    rule = {"scene": "both", "box": [32, 32, 96, 96], "fill": [[40, 40, 49, 49]]}
    (tmp_path / "scenes.json").write_text(json.dumps({digest: rule}))

    def erase(inset, *, reviewed):
        assert reviewed and inset.size == (64, 64)
        clean = inset.copy()
        clean.putpixel((60, 60), (255, 0, 0))
        return clean

    reviews = restore_images.read_reviews(tmp_path)
    restore_images.process(raw, tmp_path, erase, lambda im: im.resize((256, 256)), False, reviews)
    image.paste("white", (40, 40, 49, 49))
    image.putpixel((92, 92), (255, 0, 0))
    with Image.open(tmp_path / f"{digest}.png") as result:
        assert result.size == (256, 256)
        assert result.tobytes() == image.resize((256, 256)).tobytes()
    assert json.loads((tmp_path / f"{digest}.json").read_bytes())["review"] == rule


def test_review_does_not_count_jpeg_metadata_as_a_change(tmp_path):
    path = tmp_path / "sample.jpg"
    Image.new("RGB", (128, 128), "green").save(path)
    raw = path.read_bytes()
    reviews = {sha256(raw).hexdigest(): {"scene": "erase"}}

    def unchanged(image, *, reviewed):
        return Image.frombytes("RGB", image.size, image.tobytes())

    with pytest.raises(ValueError, match="未检出"):
        restore_images.process(raw, tmp_path, unchanged, None, False, reviews)


def test_retry_preserves_pixels_away_from_small_watermark(tmp_path):
    path = tmp_path / "sample.png"
    digest = picture(path, 128)

    def retry(image, *, reviewed):
        if image.width == 128:
            return None
        result = image.copy()
        result.paste("red", (0, 0, 16, 16))
        return result

    restore_images.process(path.read_bytes(), tmp_path, retry, None, False, {digest: {"scene": "erase"}})
    with Image.open(path) as source, Image.open(tmp_path / f"{digest}.png") as result:
        assert result.convert("RGB").getpixel((2, 2)) == (255, 0, 0)
        assert result.crop((16, 16, 128, 128)) == source.crop((16, 16, 128, 128))


def test_light_requires_its_own_models_even_if_teacher_exists(tmp_path, capsys, run):
    (tmp_path / "model").mkdir()
    (tmp_path / "model/restore.pt").touch()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/restore.py").touch()
    picture(tmp_path / "a.png")
    assert run(tmp_path, "--light", "--models", str(tmp_path)) == 1
    assert "student_restore.py" in capsys.readouterr().err
    assert not list((tmp_path / "out").iterdir())


@pytest.mark.parametrize(("row", "pixels", "color", "marked"), [
    (32, 16, 0, True),
    (32, 15, 0, False),
    (32, 16, 240, False),
    (4, 16, 240, True),
])
def test_light_cli_checks_mask_then_enlarges_and_keeps_alpha(tmp_path, monkeypatch, run, row, pixels, color, marked):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    for file in restore_images.LIGHT_FILES:
        (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / file).touch()

    class Restore:
        def __init__(self, *, library):
            assert library is None

        def erase(self, rgb):
            mask = np.zeros(rgb.shape[:2])
            # 以连续三行模拟笔画，避免单行噪点被过滤后无法验证像素阈值。
            mask[row:row + 3, 20:26] = (np.arange(18) < pixels).reshape(3, 6)
            return np.full_like(rgb, color / 255), mask

        def grow(self, rgb, height, width):
            return np.broadcast_to(rgb[0, 0], (height, width, 3))

    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setitem(sys.modules, "student_restore", SimpleNamespace(
        Restore=Restore, to_array=lambda image: np.asarray(image, np.float32) / 255,
        to_image=lambda rgb: Image.fromarray(np.rint(rgb * 255).astype(np.uint8)),
    ))
    source = tmp_path / "待审.png"
    Image.new("RGBA", (96, 64), (255, 255, 255, 123)).save(source)
    digest = sha256(source.read_bytes()).hexdigest()
    assert run(source, "--light", "--models", str(tmp_path)) == 0
    assert sha256(source.read_bytes()).hexdigest() == digest
    out = tmp_path / "out"
    issues = ["watermark", "unclear"] if marked else ["unclear"]
    assert json.loads((out / f"{digest}.json").read_text())["issues"] == issues
    with Image.open(out / f"{digest}.png") as result:
        assert result.size == (384, 256)
        assert result.getpixel((0, 0)) == (color if marked else 255,) * 3 + (123,)


@pytest.mark.parametrize(("size", "expected"), [
    ((600, 900), (1365, 2048)),
    ((3000, 1500), (3000, 1500)),
])
def test_enlargement_respects_long_side_without_shrinking(size, expected):
    assert restore_images.target_size(Image.new("RGB", size)) == expected
