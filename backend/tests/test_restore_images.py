import json
import sys
from hashlib import sha256
from io import StringIO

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
        def erase(image):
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
    assert capsys.readouterr().out.splitlines() == ["failed", "enhance", "enhance"]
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
