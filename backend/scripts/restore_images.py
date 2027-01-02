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
LIGHT_CACHE = "light-v10"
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


def visible_strokes(mask, change, *, preview=None) -> bool:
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
    # 复检时残字可能已断成短笔画。只提示人工复核，不据此改动任何像素。
    # 边缘排除单级量化噪声，画面中间仍要求明显反差。
    if preview is not None:
        evidence = change > 1.5 / 255
        evidence[margin:-margin] = change[margin:-margin] > CENTER_CHANGE
        if ((marked & evidence).sum() >= marked.sum() * .05
                and np.ptp(preview[marked], axis=0).max() > 2 / 255):
            return True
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


def diagonal_strip(original, side: int):
    import cv2

    h, w = original.shape[:2]
    center = ((w - 1) / 2, (h - 1) / 2)
    matrix = cv2.getRotationMatrix2D(center, 45, side / max(h, w))
    matrix[0, 2] += (side + 128 - w) / 2
    matrix[1, 2] += (128 - h) / 2
    strip = cv2.warpAffine(original, matrix, (side + 128, 128), borderMode=cv2.BORDER_REPLICATE)
    return strip, matrix


def diagonal_fragments(original) -> tuple[bool, bool]:
    if original.min() == original.max():
        return False, False

    import cv2
    import numpy as np

    strip, _ = diagonal_strip(original, 496)
    gray = strip.min(axis=2)
    strokes = np.clip(gray - cv2.GaussianBlur(gray, (0, 0), 3), -0.07, 0.07)

    def matches(glyph, center):
        region = strokes[32:112, center - 52:center + 52]
        template = glyph - glyph.mean()
        dot = cv2.matchTemplate(region, template, cv2.TM_CCORR)
        energy = cv2.matchTemplate(region ** 2, np.ones_like(template), cv2.TM_CCORR)
        min_contrast = 3 / 255
        scale = np.sqrt(np.maximum(energy, glyph.size * min_contrast ** 2) * (template ** 2).sum())
        return bool((dot / scale).max() > 0.50)

    oq = np.zeros((40, 56), np.float32)
    for x in (14, 39):
        cv2.circle(oq, (x, 15), 9, 1, 3)
    cv2.line(oq, (48, 5), (48, 34), 1, 3)
    letter_m = np.zeros((32, 44), np.float32)
    for x in (7, 20, 33):
        cv2.line(letter_m, (x, 7), (x, 25), 1, 3)
    for x in (14, 27):
        cv2.ellipse(letter_m, (x, 13), (6, 7), 0, 180, 360, 1, 3)
    return matches(oq, 294), matches(letter_m, 456)


def erase_diagonal(model, original, clean, middle: bool, tail: bool):
    import cv2
    import numpy as np

    h, w = original.shape[:2]
    result = clean.copy()
    domain = (middle, 544, .12, .65)
    suffix = (tail, 384, .65, .88)
    for present, side, left, right in (domain, suffix):
        if not present:
            continue
        strip, matrix = diagonal_strip(original, side)
        repaired, logits = model.look(strip)
        mask = cv2.dilate((logits > 0).astype(np.float32), np.ones((5, 5), np.uint8))
        mask[:32] = mask[112:] = 0
        mask[:, :64 + round(side * left)] = mask[:, 64 + round(side * right):] = 0
        flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
        weight = cv2.warpAffine(mask, matrix, (w, h), flags=flags)[..., None]
        patch = cv2.warpAffine(repaired, matrix, (w, h), flags=flags)
        result += (patch - result) * weight
    return result


def load_light(models: Path):
    check_models(models, light=True)
    # 管理端用 -I 启动脚本，显式加载同目录的轻量修复模块。
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import numpy as np
    from scripts import restore_diagonal as diagonal
    from scripts.restore_account import account
    from scripts.restore_marks import clipped, group_number, tilted
    from scripts.restore_badge import badge, repair_badge
    from scripts.restore_date import dated, repair_date
    from scripts.restore_detail import enhance
    from scripts.restore_footer import footer, repair_footer
    from scripts.restore_guard import edge_label, protect, secondary_label
    from scripts.restore_inset import inset, repair_inset
    from scripts.restore_signature import repair_signature, signature
    from scripts.restore_small import repair_small, small

    sys.path.insert(0, str(models / "scripts"))
    from student_restore import Restore, to_array, to_image  # type: ignore[import-not-found]

    model = Restore(library=None)

    def erase(rgb: Image.Image, *, reviewed=False, verify=False):
        alpha = to_array(rgb.getchannel("A")) if "A" in rgb.getbands() else None
        original = to_array(rgb.convert("RGB") if alpha is not None else rgb)
        clean, mask = model.erase(original)
        if clean.shape != original.shape or mask.shape != original.shape[:2]:
            raise ValueError("水印检测结果与原图尺寸不匹配")
        if reviewed:
            return to_image(clean) if (mask > 0.5).any() else None
        network = clean
        marked = visible_strokes(mask, abs(original - clean).mean(axis=2), preview=original if verify else None)
        if verify and marked:
            return rgb
        scale = diagonal.locate(original)
        transparent = diagonal.locate(alpha) if alpha is not None else None
        if ((scale and (scale != 1 or not diagonal.complete(original)))
                or (transparent and (transparent != 1 or not diagonal.complete(alpha)))):
            # 残字能检出但无法可靠反推原色。保留原尺寸，避免放大改变字形后绕过复检。
            return rgb
        stamp = badge(original, mask)
        tiny = small(original, mask) if not stamp else None
        framed = inset(original, mask)
        handwritten = dated(original)
        signed = signature(original)
        cropped = footer(original)
        middle, tail = diagonal_fragments(original) if not scale else (False, False)
        label = None
        if not (stamp or tiny or framed or signed or scale or transparent or cropped or handwritten):
            label = (account(original, mask, network) or edge_label(original, mask, network)
                     or clipped(original, mask) or group_number(original, mask) or tilted(original))
        if not (marked or label or stamp or tiny or framed or handwritten or scale or transparent or signed or cropped or middle or tail):
            return None
        if stamp:
            clean = repair_badge(original, clean, mask, stamp)
            if stamp[0] == "rednote":
                label = secondary_label(original, mask, network)
        elif tiny:
            clean = repair_small(original, clean, mask, tiny)
        else:
            # 已定位的账号只改动对应区域，避免网络把同一画面的印章也抹掉。
            clean = protect(original, clean, mask) if marked and label is None else original
        if label:
            box, replacement = label
            if clean is original:
                clean = original.copy()
            clean[box] = replacement
        if framed:
            clean = repair_inset(original, clean, mask, network)
        if handwritten:
            clean = repair_date(original, clean)
            if dated(clean):
                return rgb
        if signed:
            clean = repair_signature(model, original, clean)
            if signature(clean):
                return rgb
        if cropped:
            clean = repair_footer(original, clean)
            if footer(clean):
                return rgb
        if scale == 1:
            clean = diagonal.remove(original, clean)
        elif middle or tail:
            clean = erase_diagonal(model, original, clean, middle, tail)
        if clean is original and not transparent:
            return rgb
        result = to_image(clean)
        # 不能靠放大改变残字形状绕过复检。量化后未改动的角标保持原尺寸。
        if (stamp or tiny) and not transparent and np.array_equal(np.asarray(result), np.asarray(rgb.convert("RGB"))):
            return rgb
        if scale or transparent:
            result.info["preserve_detail"] = True
        if transparent == 1:
            repaired = diagonal.remove_alpha(alpha)
            result.putalpha(Image.fromarray(np.rint(np.clip(repaired, 0, 1) * 255).astype(np.uint8)))
        return result

    def enlarge(rgb: Image.Image):
        width, height = target_size(rgb)
        # 已还原的斜字底图直接插值，避免高清网络抹掉原来的发丝、水纹。
        if rgb.info.get("preserve_detail"):
            return rgb.resize((width, height), Image.Resampling.LANCZOS)
        return enhance(rgb, model, width, height)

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


def detection_input(rgb, alpha):
    if alpha is None:
        return rgb
    source = rgb.copy()
    source.putalpha(alpha)
    return source


def residual_watermark(png: Path, erase) -> bool:
    # 从落盘文件复检，包括放大及透明通道写回产生的变化，不套用原图复核清单。
    with Image.open(png) as image:
        alpha = image.getchannel("A") if "A" in image.getbands() else None
        rgb = image.convert("RGB")
        if alpha is not None:
            rgb.paste("white", mask=alpha.point(lambda a: 0 if a else 255))
        return erase(detection_input(rgb, alpha), verify=True) is not None


def process(raw: bytes, out: Path, erase, enlarge, scan_only: bool, reviews: dict | None = None,
            *, light: bool = False) -> str:
    digest = sha256(raw).hexdigest()
    with Image.open(BytesIO(raw), formats=("PNG", "JPEG")) as source:
        if (getattr(source, "is_animated", False) or source.get_format_mimetype() == "image/apng"
                or min(source.size) < 32 or max(source.size) > 4096 or source.width * source.height > 8_000_000):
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
    keep_size = False
    if review:
        scene = review["scene"]
        issues = SCENE_ISSUES[scene]
        record["review"] = review
        if "watermark" in issues:
            erase_reviewed(rgb, review, erase)
    else:
        source_rgb = detection_input(rgb, alpha) if light else rgb
        clean = erase(source_rgb)
        keep_size = light and clean is source_rgb
        if clean is not None:
            if "A" in clean.getbands():
                alpha = clean.getchannel("A")
                clean = clean.convert("RGB")
            rgb = clean
        scene, issues = SCENES[clean is not None, unclear(rgb)]
    record["issues"] = issues
    target = out / f"{digest}.png"
    report = out / f"{digest}.json"
    if scan_only and issues and not report.is_symlink() and not target.is_symlink():
        with suppress(OSError, ValueError):
            if report.is_file() and report.stat().st_size <= 4096 and target.is_file():
                previous = json.loads(report.read_bytes())
                if light and isinstance(previous, dict) and isinstance(previous.get("residual_watermark"), bool):
                    previous.pop("residual_watermark")
                if previous == {**record, "restored": sha256(target.read_bytes()).hexdigest()}:
                    return scene

    with TemporaryDirectory(dir=out) as stage:
        if scene != "keep" and not scan_only:
            if scene in ("enhance", "both") and not keep_size:
                rgb = enlarge(rgb)
            if alpha is not None:
                rgb.putalpha(alpha.resize(rgb.size, Image.Resampling.LANCZOS))
            png = Path(stage) / "result.png"
            rgb.save(png)
            record["restored"] = sha256(png.read_bytes()).hexdigest()
            if light:
                record["residual_watermark"] = residual_watermark(png, erase)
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


def worker(out: Path, erase, enlarge, reviews, *, light: bool = False) -> None:
    for line in sys.stdin:
        path, expected = json.loads(line)
        source = Path(path)
        try:
            if source.is_symlink() or not source.is_file() or source.parent.resolve() == out:
                raise ValueError("原图路径已改变")
            raw = static_source(source)
            if raw is None or sha256(raw).hexdigest() != expected:
                raise ValueError("原图已改变")
            scene = process(raw, out, erase, enlarge, False, reviews, light=light)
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
    parser.add_argument("--out", required=True, type=Path, help=f"另存检测记录和修复图的目录，轻量版在 .restore 下使用 {LIGHT_CACHE} 子目录")
    parser.add_argument("--review-dir", type=Path, help=f"读取此目录中的 scenes.json，默认使用结果目录，.restore/{LIGHT_CACHE} 与上级共用")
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
        out = out / LIGHT_CACHE
    review_dir = out
    if out.parent.name == ".restore" and out.name in ("light", "light-v7", "light-v8", "light-v9", LIGHT_CACHE):
        if not args.light:
            parser.error("轻量模型的结果目录不能用于完整版")
        # 兼容原来的批处理命令，旧报告和预览保留在原处。
        out = out.parent / LIGHT_CACHE
        if out.resolve() != out:
            parser.error("轻量模型必须使用独立结果目录")
        review_dir = out.parent
    try:
        reviews = read_reviews(args.review_dir or review_dir)
    except (OSError, RecursionError, ValueError) as error:
        print(f"无法读取复核清单：{error}", file=sys.stderr)
        return 1
    if args.worker:
        out.mkdir(parents=True, exist_ok=True)
        erase, enlarge = load_model(models.resolve())
        worker(out, erase, enlarge, reviews, light=args.light)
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
    checked = 0
    for path in files:
        if args.limit is not None and checked >= args.limit:
            break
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
            scene = process(raw, out, erase, enlarge, args.scan_only, reviews, light=args.light)
            print(path.name, scene, flush=True)
        except IMAGE_ERRORS as error:
            print(f"{path.name} 无法修复：{error}", file=sys.stderr)
            status = 1
        checked += 1
    return status


if __name__ == "__main__":
    sys.exit(main())
