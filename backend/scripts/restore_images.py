# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["torch==2.12.1", "opencv-python-headless>=4.10", "numpy>=1.26", "pillow>=11"]
# ///
"""用 naiwa-yolo-model 的 Restore 检测水印，按需去水印和放大。结果按原图摘要另存。"""
import argparse
import json
import sys
from collections.abc import Callable
from hashlib import sha256
from io import BytesIO
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageFilter, ImageOps, ImageStat

SCENES = {
    (False, False): ("keep", []),
    (True, False): ("erase", ["watermark"]),
    (False, True): ("enhance", ["unclear"]),
    (True, True): ("both", ["watermark", "unclear"]),
}
IMAGE_ERRORS = (OSError, SyntaxError, ValueError, RuntimeError, Image.DecompressionBombError)
LIGHT_FILES = (
    "scripts/student_restore.py", "scripts/student_core.py", "scripts/restore_text.py",
    "scripts/gallery_check.py", "model/gallery.json",
    "model/student/restore_erase.onnx", "model/student/restore_grow4.onnx", "model/student/restore_grow2.onnx",
)


def check_models(models: Path, *, light: bool) -> None:
    for file in LIGHT_FILES if light else ("scripts/restore.py", "model/restore.pt"):
        if not (models / file).is_file():
            raise FileNotFoundError(f"找不到 {models / file}")


def unclear(image: Image.Image) -> bool:
    if max(image.size) < 320:
        return True
    # 统一观察尺度。拉普拉斯方差小，表示边缘不够清晰，也可能是大面积纯色。
    gray = image.convert("L")
    gray.thumbnail((512, 512))
    edges = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128))
    return ImageStat.Stat(edges.crop((1, 1, edges.width - 1, edges.height - 1))).var[0] < 35


def has_watermark(original, clean, mask, *, channel: int) -> bool:
    height, width = mask.shape
    marked = mask > 0.5
    count = marked.sum().item()
    if count < max(16, 0.0002 * width * height):
        return False
    # 靠近上下边缘的水印可能很淡。画面中部的低对比度斑块常是奶蛙身体的一部分。
    strong = abs(original - clean).mean(channel) > 32 / 255
    margin = height // 5
    strong[:margin] = True
    strong[-margin:] = True
    return (marked & strong).sum().item() >= count * 0.05


def target_size(rgb: Image.Image) -> tuple[int, int]:
    scale = max(1., min(4., 2048 / max(rgb.size)))
    return round(rgb.width * scale), round(rgb.height * scale)


def load_light(models: Path):
    check_models(models, light=True)
    sys.path.insert(0, str(models / "scripts"))
    from student_restore import Restore, to_array, to_image  # type: ignore[import-not-found]

    model = Restore(library=None)

    def erase(rgb: Image.Image):
        original = to_array(rgb)
        clean, mask = model.erase(original)
        return to_image(clean) if has_watermark(original, clean, mask, channel=2) else None

    def enlarge(rgb: Image.Image):
        width, height = target_size(rgb)
        # 轻量模型在目标长边接近原图时只做缩放。限制输入尺寸，让模糊大图也经过修复网络。
        if max(rgb.size) > 1024:
            rgb = ImageOps.contain(rgb, (1024, 1024), Image.Resampling.LANCZOS)
        return to_image(model.grow(to_array(rgb), height, width))

    return erase, enlarge


def load(models: Path):
    check_models(models, light=False)
    sys.path.insert(0, str(models / "scripts"))
    from restore import Restore, to_image, to_tensor  # type: ignore[import-not-found]

    model = Restore(detail=None, library=None)

    def erase(rgb: Image.Image):
        original = to_tensor(rgb).to(model.device)
        clean, mask = model.erase(original)
        return to_image(clean) if has_watermark(original[0], clean[0], mask[0, 0], channel=0) else None

    def enlarge(rgb: Image.Image):
        # 网络固定放大四倍，先限制中间图的尺寸。超大模糊图仍按原尺寸输出。
        size = target_size(rgb)
        rgb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        sharp = to_image(model.enlarge(to_tensor(rgb).to(model.device)))
        return sharp.resize(size, Image.Resampling.LANCZOS)

    return erase, enlarge


def process(
    raw: bytes,
    out: Path,
    erase,
    enlarge,
    scan_only: bool,
    on_stage: Callable[[str], None] | None = None,
) -> str:
    digest = sha256(raw).hexdigest()
    with Image.open(BytesIO(raw), formats=("PNG", "JPEG")) as source:
        if (getattr(source, "is_animated", False) or min(source.size) < 32 or max(source.size) > 4096
                or source.width * source.height > 8_000_000):
            raise ValueError("仅支持边长 32 到 4096 像素、总计不超过 800 万像素的静图")
        image = ImageOps.exif_transpose(source)

    alpha = None
    if "A" in image.getbands() or "transparency" in image.info:
        image = image.convert("RGBA")
        alpha = image.getchannel("A")
    rgb = image.convert("RGB")
    if alpha is not None:
        # 透明像素可能藏着旧图。半透明边缘保留原色，避免放回透明度后出现白边。
        rgb.paste("white", mask=alpha.point(lambda a: 0 if a else 255))
    if on_stage is not None:
        on_stage("detecting")
    clean = erase(rgb)
    scene, issues = SCENES[clean is not None, unclear(rgb)]
    record: dict[str, object] = {"issues": issues}

    if scene != "keep" and not scan_only:
        if clean is not None:
            rgb = clean
        if scene in ("enhance", "both"):
            if on_stage is not None:
                on_stage("enhancing")
            rgb = enlarge(rgb)
        if alpha is not None:
            rgb.putalpha(alpha.resize(rgb.size, Image.Resampling.LANCZOS))
    if on_stage is not None:
        on_stage("saving")
    with TemporaryDirectory(dir=out) as stage:
        if scene != "keep" and not scan_only:
            png = Path(stage) / "result.png"
            rgb.save(png)
            record["restored"] = sha256(png.read_bytes()).hexdigest()
            png.replace(out / f"{digest}.png")
        report = Path(stage) / "result.json"
        report.write_text(json.dumps(record), encoding="utf-8")
        report.replace(out / f"{digest}.json")
    return scene


def worker(out: Path, erase, enlarge) -> None:
    # 管理端每次只派一张。关闭输入后退出，无需中断正在写入的文件。
    for line in sys.stdin:
        path, expected = json.loads(line)
        source = Path(path)
        try:
            if source.is_symlink() or not source.is_file() or source.parent.resolve() == out:
                raise ValueError("原图路径已改变")
            raw = source.read_bytes()
            if sha256(raw).hexdigest() != expected:
                raise ValueError("原图已改变")
            scene = process(
                raw,
                out,
                erase,
                enlarge,
                False,
                on_stage=lambda step: print(f"stage:{step}", flush=True),
            )
        except IMAGE_ERRORS as error:
            print(f"{source.name} 无法修复：{error}", file=sys.stderr)
            scene = "failed"
        print(scene, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path(__file__).resolve().parents[3] / "naiwa-yolo-model")
    parser.add_argument("--light", action="store_true", help="使用模型仓库中的轻量 ONNX 模型")
    source_arg = parser.add_mutually_exclusive_group(required=True)
    source_arg.add_argument("--source", type=Path, help="原图文件或目录，只处理目录第一层")
    source_arg.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--out", required=True, type=Path, help="另存检测记录和修复图的目录")
    parser.add_argument("--limit", type=int, help="最多检查几张")
    parser.add_argument("--scan-only", action="store_true", help="只更新检测记录，不生成或改动修复图")
    args = parser.parse_args()
    out = args.out.resolve()
    load_model = load_light if args.light else load
    if args.worker:
        out.mkdir(parents=True, exist_ok=True)
        worker(out, *load_model(args.models.resolve()))
        return 0
    source = args.source.resolve()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit 必须大于零")
    if source.is_dir():
        files = sorted(p for p in source.iterdir() if not p.name.startswith(".") and not p.is_symlink()
                       and p.suffix.lower() in {".jpg", ".jpeg", ".png"} and p.is_file())
    else:
        files = [source]
    if out == (source if source.is_dir() else source.parent):
        parser.error("结果目录不能与原图目录相同")
    out.mkdir(parents=True, exist_ok=True)
    try:
        erase, enlarge = load_model(args.models.resolve())
    except (OSError, ImportError, RuntimeError, SyntaxError, ValueError) as error:
        print(f"无法加载 Restore：{error}", file=sys.stderr)
        return 1
    status = 0
    for path in islice(files, args.limit):
        try:
            scene = process(path.read_bytes(), out, erase, enlarge, args.scan_only)
            print(path.name, scene, flush=True)
        except IMAGE_ERRORS as error:
            print(f"{path.name} 无法修复：{error}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
