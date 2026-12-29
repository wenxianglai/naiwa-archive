import json
import sys
from hashlib import sha256
from io import StringIO
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFilter

from scripts import restore_images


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
            return Image.new("RGB", image.size, "red") if mark else None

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
    (0, 16, 240, True),
])
def test_light_cli_checks_mask_then_enlarges_and_keeps_alpha(tmp_path, monkeypatch, run, row, pixels, color, marked):
    np = pytest.importorskip("numpy")
    for file in restore_images.LIGHT_FILES:
        (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / file).touch()

    class Restore:
        def __init__(self, *, library):
            assert library is None

        def erase(self, rgb):
            mask = np.zeros(rgb.shape[:2])
            mask[row, :pixels] = 1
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
