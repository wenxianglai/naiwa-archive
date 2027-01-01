# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["torch==2.12.1", "opencv-python-headless>=4.10", "numpy>=1.26", "pillow>=11"]
# ///
"""用 naiwa-yolo-model 的 Restore 检测水印，按需去水印和放大。结果按原图摘要另存。"""
import argparse
import json
import re
import sys
from contextlib import suppress
from hashlib import sha256
from io import BytesIO
from itertools import islice
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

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
REPORT_VERSION = 4
SCENE_ISSUES = dict(SCENES.values())
LIGHT_FILES = (
    "scripts/student_restore.py", "scripts/student_core.py",
    "model/student/restore_erase.onnx", "model/student/restore_grow4.onnx", "model/student/restore_grow2.onnx",
)


def check_models(models: Path, *, light: bool) -> None:
    for file in LIGHT_FILES if light else ("scripts/restore.py", "model/restore.pt"):
        if not (models / file).is_file():
            raise FileNotFoundError(f"找不到 {models / file}")


def valid_box(box, minimum: int) -> bool:
    return (isinstance(box, list) and len(box) == 4 and all(type(n) is int for n in box)
            and 0 <= box[0] <= box[2] - minimum and 0 <= box[1] <= box[3] - minimum)


def read_reviews(folder: Path) -> dict[str, dict]:
    path = folder / "scenes.json"
    try:
        if not S_ISREG(path.lstat().st_mode):
            raise ValueError("复核清单必须是普通文件")
        reviews = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    if not isinstance(reviews, dict):
        raise ValueError("复核清单必须按原图 SHA-256 索引")
    for digest, review in reviews.items():
        if (not re.fullmatch("[0-9a-f]{64}", digest) or not isinstance(review, dict)
                or review.keys() - {"scene", "box", "fill"} or not isinstance(review.get("scene"), str)
                or review["scene"] not in SCENE_ISSUES):
            raise ValueError("复核记录的摘要或处理方式无效")
        if ("box" in review or "fill" in review) and review["scene"] not in ("erase", "both"):
            raise ValueError("只有去水印时可以指定修补区域")
        if "box" in review and not valid_box(review["box"], 32):
            raise ValueError("复核记录中的内图范围无效")
        if "fill" in review:
            regions = review["fill"]
            if (not isinstance(regions, list) or not 1 <= len(regions) <= 8
                    or not all(valid_box(region, 1) for region in regions)):
                raise ValueError("复核记录中的残留水印范围无效")
    return reviews


def unclear(image: Image.Image) -> bool:
    if max(image.size) < 320:
        return True
    gray = image.convert("L")
    gray.thumbnail((512, 512))
    edges = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128))
    edges = edges.crop((1, 1, edges.width - 1, edges.height - 1))
    if max(image.size) <= 480:
        # 动图截帧的网点遍布画面，普通轮廓只占少量像素。卷积结果以 128 为零点。
        histogram = edges.histogram()
        if sum(histogram[90:167]) < edges.width * edges.height * 2 / 3:
            return True
    return ImageStat.Stat(edges).var[0] < MIN_EDGE_VARIANCE


def has_watermark(original, clean, mask) -> bool:
    change = (original - clean).abs().mean(dim=1)
    return visible_strokes(mask[0, 0].cpu().numpy(), change[0].cpu().numpy())


def visible_strokes(mask, change) -> bool:
    import cv2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]

    height, width = mask.shape
    if change.shape != mask.shape or not np.isfinite(mask).all() or not np.isfinite(change).all():
        raise ValueError("水印检测结果无效")
    marked = mask > 0.5
    minimum = max(16, 0.0002 * width * height)
    if marked.sum().item() < minimum:
        return False
    margin = height // 5
    visible = change > EDGE_CHANGE
    visible[margin:-margin] = change[margin:-margin] > CENTER_CHANGE
    # 按相邻笔画分别判断，避免把散落的高光、纹理和衣扣拼成水印。
    pixels = marked.astype("uint8")
    changed = marked & visible
    joined = cv2.dilate(pixels, np.ones((3, 5), "uint8"))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(joined)
    for label, (x, y, w, h, _) in enumerate(stats[1:], 1):
        if w < max(0.07 * width, 2 * h) or h < 5:
            continue
        region = np.s_[y:y+h, x:x+w]
        component = labels[region] == label
        size = pixels[region][component].sum()
        if size >= minimum and changed[region][component].sum() >= size * 0.05:
            return True
    return False


def target_size(rgb: Image.Image) -> tuple[int, int]:
    scale = max(1., min(4., 2048 / max(rgb.size)))
    return round(rgb.width * scale), round(rgb.height * scale)


def load_light(models: Path):
    check_models(models, light=True)
    sys.path.insert(0, str(models / "scripts"))
    from student_restore import Restore, to_array, to_image  # type: ignore[import-not-found]

    model = Restore(library=None)

    def erase(rgb: Image.Image, *, reviewed=False):
        original = to_array(rgb)
        clean, mask = model.erase(original)
        if clean.shape != original.shape or mask.shape != original.shape[:2]:
            raise ValueError("水印检测结果与原图尺寸不匹配")
        if reviewed:
            return to_image(clean) if (mask > 0.5).any() else None
        return to_image(clean) if visible_strokes(mask, abs(original - clean).mean(axis=2)) else None

    def enlarge(rgb: Image.Image):
        width, height = target_size(rgb)
        # 输入和输出尺寸接近时模型只会缩放，先缩小模糊大图以启用高清修复。
        if max(rgb.size) > 1024:
            rgb = ImageOps.contain(rgb, (1024, 1024), Image.Resampling.LANCZOS)
        return to_image(model.grow(to_array(rgb), height, width))

    return erase, enlarge


def load(models: Path):
    check_models(models, light=False)
    sys.path.insert(0, str(models / "scripts"))
    from restore import Restore, to_image, to_tensor  # type: ignore[import-not-found]

    model = Restore(detail=None, library=None)

    def erase(rgb: Image.Image, *, reviewed=False):
        original = to_tensor(rgb).to(model.device)
        clean, mask = model.erase(original)
        if reviewed:
            return to_image(clean) if (mask > 0.5).any().item() else None
        return to_image(clean) if has_watermark(original, clean, mask) else None

    def enlarge(rgb: Image.Image):
        # 网络固定放大四倍，先限制中间图的尺寸。超大模糊图仍按原尺寸输出。
        size = target_size(rgb)
        rgb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        sharp = to_image(model.enlarge(to_tensor(rgb).to(model.device)))
        return sharp.resize(size, Image.Resampling.LANCZOS)

    return erase, enlarge


def fill_residuals(clean: Image.Image, box: tuple, regions: list) -> Image.Image:
    left, top, right, bottom = box
    mask = Image.new("L", clean.size)
    for x, y, r, b in regions:
        if x < left or y < top or r > right or b > bottom:
            raise ValueError("残留水印超出去水印范围")
        mask.paste(255, (x - left, y - top, r - left, b - top))
    if mask.histogram()[255] * 10 > clean.width * clean.height:
        raise ValueError("残留水印修补面积超过去水印范围的十分之一")

    import cv2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]

    return Image.fromarray(cv2.inpaint(np.asarray(clean), np.asarray(mask), 5, cv2.INPAINT_TELEA))


def erase_reviewed(rgb: Image.Image, review: dict, erase) -> None:
    box = tuple(review.get("box", (0, 0, rgb.width, rgb.height)))
    if box[2] > rgb.width or box[3] > rgb.height:
        raise ValueError("内图超出原图范围")
    inset = rgb.crop(box)
    clean = erase(inset, reviewed=True)
    if clean is None and max(inset.size) <= 256:
        larger = inset.resize((inset.width * 2, inset.height * 2), Image.Resampling.LANCZOS)
        retry = erase(larger, reviewed=True)
        if retry is not None:
            # 只贴回模型改过的像素，避免二次缩放使整张小图变糊。
            changed = ImageChops.difference(retry, larger).convert("L").point(lambda n: 255 if n else 0)
            clean = Image.composite(retry.resize(inset.size, Image.Resampling.LANCZOS), inset,
                                    changed.resize(inset.size, Image.Resampling.BOX))
    if clean is None or ImageChops.difference(clean, inset).getbbox() is None:
        raise ValueError("复核区域未检出可去除的水印")
    if "fill" in review:
        clean = fill_residuals(clean, box, review["fill"])
        if ImageChops.difference(clean, inset).getbbox() is None:
            raise ValueError("局部修补后图片没有变化")
    rgb.paste(clean, box)


def process(raw: bytes, out: Path, erase, enlarge, scan_only: bool, reviews: dict | None = None) -> str:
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
    review = reviews.get(digest) if reviews else None
    record: dict[str, object] = {"version": REPORT_VERSION}
    if review:
        scene = review["scene"]
        issues = SCENE_ISSUES[scene]
        record["review"] = review
        if "watermark" in issues:
            erase_reviewed(rgb, review, erase)
    else:
        clean = erase(rgb)
        if clean is not None:
            rgb = clean
        scene, issues = SCENES[clean is not None, unclear(rgb)]
    record["issues"] = issues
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


def static_source(path: Path) -> bytes | None:
    # The standalone worker has no app dependencies. Skip GIFs before reading their bodies.
    if path.suffix.lower() == ".gif":
        return None
    with path.open("rb") as stream:
        header = stream.read(6)
        if header in (b"GIF87a", b"GIF89a"):
            return None
        return header + stream.read()


def worker(out: Path, erase, enlarge, reviews) -> None:
    for line in sys.stdin:
        path, expected = json.loads(line)
        source = Path(path)
        try:
            if source.is_symlink() or not source.is_file() or source.parent.resolve() == out:
                raise ValueError("原图路径已改变")
            raw = static_source(source)
            if raw is None or sha256(raw).hexdigest() != expected:
                raise ValueError("原图已改变")
            scene = process(raw, out, erase, enlarge, False, reviews)
        except IMAGE_ERRORS as error:
            print(f"{source.name} 无法修复：{error}", file=sys.stderr)
            scene = "failed"
        print(scene, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, help="模型仓库目录")
    parser.add_argument("--light", action="store_true", help="使用轻量 ONNX 模型")
    source_arg = parser.add_mutually_exclusive_group(required=True)
    source_arg.add_argument("--source", type=Path, help="原图文件或目录，只处理目录第一层")
    source_arg.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--out", required=True, type=Path, help="另存检测记录和修复图的目录，轻量版在 .restore 下使用 light 子目录")
    parser.add_argument("--review-dir", type=Path, help="读取此目录中的 scenes.json，默认使用结果目录，.restore/light 与上级共用")
    parser.add_argument("--limit", type=int, help="最多检查几张")
    parser.add_argument("--scan-only", action="store_true", help="只更新检测记录，不生成或改动修复图")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[2]
    if args.light:
        local = project / ".naiwa-light"
        models = args.models or (local if local.is_dir() else project / "models/light")
        load_model = load_light
    else:
        models = args.models or project.parent / "naiwa-yolo-model"
        load_model = load
    out = args.out.resolve()
    if args.light and out.name == ".restore":
        out = out / "light"
    review_dir = out
    if out.name == "light" and out.parent.name == ".restore":
        if not args.light or out.resolve() != out:
            parser.error(".restore/light 必须是轻量模型的独立结果目录")
        review_dir = out.parent
    try:
        reviews = read_reviews(args.review_dir or review_dir)
    except (OSError, RecursionError, ValueError) as error:
        print(f"无法读取复核清单：{error}", file=sys.stderr)
        return 1
    if args.worker:
        out.mkdir(parents=True, exist_ok=True)
        erase, enlarge = load_model(models.resolve())
        worker(out, erase, enlarge, reviews)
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
    model = None
    status = 0
    for path in islice(files, args.limit):
        try:
            raw = static_source(path)
            if raw is None:
                print(path.name, "GIF 不支持自动修复，已跳过")
                continue
            if model is None:
                try:
                    model = load_model(models.resolve())
                except (OSError, ImportError, RuntimeError, SyntaxError, ValueError) as error:
                    print(f"无法加载 Restore：{error}", file=sys.stderr)
                    return 1
            erase, enlarge = model
            scene = process(raw, out, erase, enlarge, args.scan_only, reviews)
            print(path.name, scene, flush=True)
        except IMAGE_ERRORS as error:
            print(f"{path.name} 无法修复：{error}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
