# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["torch==2.12.1", "opencv-python-headless>=4.10", "numpy>=1.26", "pillow>=11"]
# ///
"""用 naiwa-yolo-model 的 Restore 检测水印，按需去水印和放大。结果按原图摘要另存。"""
import argparse
import json
import sys
from contextlib import suppress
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
MIN_EDGE_VARIANCE = 35
EDGE_CHANGE = 4 / 255
CENTER_CHANGE = 32 / 255
REPORT_VERSION = 2


def unclear(image: Image.Image) -> bool:
    if max(image.size) < 320:
        return True
    gray = image.convert("L")
    gray.thumbnail((512, 512))
    edges = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128))
    return ImageStat.Stat(edges.crop((1, 1, edges.width - 1, edges.height - 1))).var[0] < MIN_EDGE_VARIANCE


def has_watermark(original, clean, mask) -> bool:
    height, width = original.shape[-2:]
    marked = mask > 0.5
    count = marked.sum().item()
    if count < max(16, 0.0002 * width * height):
        return False
    change = (original - clean).abs().mean(dim=1, keepdim=True)
    margin = height // 5
    visible = change > EDGE_CHANGE
    visible[:, :, margin:-margin] = change[:, :, margin:-margin] > CENTER_CHANGE
    return (marked & visible).sum().item() >= count * 0.05


def load(models: Path):
    if not (models / "scripts/restore.py").is_file() or not (models / "model/restore.pt").is_file():
        raise FileNotFoundError(f"请检查 {models} 下的 scripts/restore.py 和 model/restore.pt")
    sys.path.insert(0, str(models / "scripts"))
    from restore import Restore, to_image, to_tensor

    model = Restore(detail=None, library=None)

    def erase(rgb: Image.Image):
        original = to_tensor(rgb).to(model.device)
        clean, mask = model.erase(original)
        return to_image(clean) if has_watermark(original, clean, mask) else None

    def enlarge(rgb: Image.Image):
        # 网络固定放大四倍，先限制中间图的尺寸。超大模糊图仍按原尺寸输出。
        scale = max(1., min(4., 2048 / max(rgb.size)))
        size = tuple(round(n * scale) for n in rgb.size)
        rgb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        sharp = to_image(model.enlarge(to_tensor(rgb).to(model.device)))
        return sharp.resize(size, Image.Resampling.LANCZOS)

    return erase, enlarge


def process(raw: bytes, out: Path, erase, enlarge, scan_only: bool) -> str:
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
    clean = erase(rgb)
    if clean is not None:
        rgb = clean
    scene, issues = SCENES[clean is not None, unclear(rgb)]
    record: dict[str, object] = {"issues": issues, "version": REPORT_VERSION}
    target = out / f"{digest}.png"
    report = out / f"{digest}.json"
    if scan_only and issues and not report.is_symlink() and not target.is_symlink():
        with suppress(OSError, ValueError):
            if report.is_file() and report.stat().st_size <= 4096 and target.is_file():
                previous = json.loads(report.read_bytes())
                if previous == {**record, "restored": sha256(target.read_bytes()).hexdigest()}:
                    return scene

    with TemporaryDirectory(dir=out) as stage:
        if scene != "keep" and not scan_only:
            if scene in ("enhance", "both"):
                rgb = enlarge(rgb)
            if alpha is not None:
                rgb.putalpha(alpha.resize(rgb.size, Image.Resampling.LANCZOS))
            png = Path(stage) / "result.png"
            rgb.save(png)
            record["restored"] = sha256(png.read_bytes()).hexdigest()
            png.replace(target)
        staged = Path(stage) / "result.json"
        staged.write_text(json.dumps(record), encoding="utf-8")
        staged.replace(report)
    return scene


def worker(out: Path, erase, enlarge) -> None:
    for line in sys.stdin:
        path, expected = json.loads(line)
        source = Path(path)
        try:
            if source.is_symlink() or not source.is_file() or source.parent.resolve() == out:
                raise ValueError("原图路径已改变")
            raw = source.read_bytes()
            if sha256(raw).hexdigest() != expected:
                raise ValueError("原图已改变")
            scene = process(raw, out, erase, enlarge, False)
        except IMAGE_ERRORS as error:
            print(f"{source.name} 无法修复：{error}", file=sys.stderr)
            scene = "failed"
        print(scene, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path(__file__).resolve().parents[3] / "naiwa-yolo-model")
    source_arg = parser.add_mutually_exclusive_group(required=True)
    source_arg.add_argument("--source", type=Path, help="原图文件或目录，只处理目录第一层")
    source_arg.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--out", required=True, type=Path, help="另存检测记录和修复图的目录")
    parser.add_argument("--limit", type=int, help="最多检查几张")
    parser.add_argument("--scan-only", action="store_true", help="只更新检测记录，不生成或改动修复图")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.worker:
        out.mkdir(parents=True, exist_ok=True)
        worker(out, *load(args.models.resolve()))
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
        erase, enlarge = load(args.models.resolve())
    except (OSError, ImportError, RuntimeError) as error:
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
