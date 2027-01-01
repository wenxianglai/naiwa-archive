"""轻量高清预览保留像素画的硬边和原图的细纹。"""

import cv2  # type: ignore[import-not-found]
import numpy as np
from PIL import Image, ImageOps


def _pixel_art(rgb: Image.Image) -> bool:
    # JPEG 会给色块带来少量噪点。看横纵两个方向的强边有多少是单像素陡变。
    gray = np.asarray(rgb.convert("L"), np.int16)
    for axis in (0, 1):
        step = np.abs(np.diff(gray, axis=axis))
        hard = np.count_nonzero(step > 128)
        if hard < max(8, .005 * step.size, .35 * np.count_nonzero(step > 40)):
            return False
    return True


def enhance(rgb: Image.Image, model, width: int, height: int) -> Image.Image:
    size = width, height
    if max(rgb.size) <= 1024 and _pixel_art(rgb):
        return rgb.resize(size, Image.Resampling.NEAREST)

    # 只缩小网络输入。底图始终从原图直接放大，避免先缩小再放大丢失积雪和高光。
    source = rgb
    if max(rgb.size) > 1024:
        source = ImageOps.contain(rgb, (1024, 1024), Image.Resampling.LANCZOS)
    grown = model.grow(np.asarray(source, np.float32) / 255, height, width)
    if grown.shape[:2] != (height, width):
        return Image.fromarray(np.rint(np.clip(grown, 0, 1) * 255).astype(np.uint8))

    base = rgb.resize(size, Image.Resampling.LANCZOS)
    gray = np.asarray(base.convert("L"), np.float32)
    radius = max(width, height) / max(rgb.size)
    detail = gray - cv2.GaussianBlur(gray, (0, 0), radius)
    # 只接纳与原有明暗起伏同向的亮度变化，保持平坦区和色相。
    delta = cv2.cvtColor(grown.astype(np.float32, copy=False), cv2.COLOR_RGB2GRAY) * 255 - gray
    aligned = np.clip(delta, np.minimum(detail, 0), np.maximum(detail, 0))
    boost = np.clip(.35 * aligned, -8, 8)
    if radius >= 3:
        # 四倍网络的细节集中在窄边缘上。去掉缓慢变化的亮度偏差，避免把阴影一起加深。
        fine = delta - cv2.GaussianBlur(delta, (0, 0), radius)
        bound = 1.5 * detail
        sharpen = np.clip(.8 * np.clip(fine, np.minimum(bound, 0), np.maximum(bound, 0)), -28, 28)
        # 模型与底图的局部平均偏差从 16 到 32 级时，渐退回保守的细节保护。
        deviation = cv2.GaussianBlur(np.abs(delta), (0, 0), radius)
        boost += (sharpen - boost) * np.clip((32 - deviation) / 16, 0, 1)
    boost = np.rint(boost).astype(np.int16)
    result = np.asarray(base) + boost[..., None]
    return Image.fromarray(np.clip(result, 0, 255).astype(np.uint8))
