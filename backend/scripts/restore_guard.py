"""限制轻量模型的通用擦除范围。检测结果仍交给复检。"""

import cv2  # type: ignore[import-not-found]
import numpy as np


def _safe(source, repaired, region, bounds, shape):
    x, y, width, height = bounds
    rows, cols = shape
    # 只修较短的角标。横跨大块地面或阴影的账号条不能用周围底色覆盖。
    if (min(x, cols - x - width) > cols * .08 or min(y, rows - y - height) > rows * .08
            or width > cols * .21 or height > rows * .14 or not 1.7 <= width / height <= 9
            or height < max(3, min(rows, cols) * .012)):
        return False

    # 背景纯色时也会出现高置信度掩膜，缺少可辨的笔画就保留原图。
    diff = (source[region] - repaired[region]).mean(axis=1)
    if np.count_nonzero(abs(diff) > 9 / 255) < max(3, diff.size * .02):
        return False

    # 观察掩膜外的一圈背景，纹理密集或有清晰的线条穿入时不做填补。
    # 跳过紧贴掩膜的一像素，避免 Sobel 将水印本身算作背景边缘。
    border = cv2.distanceTransform((~region).astype(np.uint8), cv2.DIST_C, 3)
    ring = (border > 1) & (border <= 5)
    if not ring.any():
        return False
    gray = cv2.cvtColor(source.astype(np.float32, copy=False), cv2.COLOR_RGB2GRAY)
    edge = cv2.magnitude(cv2.Sobel(gray, -1, 1, 0), cv2.Sobel(gray, -1, 0, 1))
    texture, line = np.percentile(edge[ring], [95, 99.5]) * (255 / 4)
    low, high = np.percentile(source[ring], [2, 98], axis=0)
    return texture < 18 and line < 36 and (high - low).max() < 45 / 255


def _fill(source, repaired, region, pad):
    # 模型常留下浅色圆角框或账号底色。仅在周围是平滑背景时补齐，
    # 掩膜靠近轮廓时宁可保留原图，交给审核员。
    y, x = np.where(region)
    mask = np.zeros(region.shape, np.uint8)
    mask[max(0, y.min() - pad):y.max() + pad + 1,
         max(0, x.min() - pad):x.max() + pad + 1] = 1
    distance = cv2.distanceTransform(1 - mask, cv2.DIST_C, 3)
    outside = source[(distance > 0) & (distance <= 3)]
    if len(outside) < 12:
        return None
    lo, hi = np.percentile(outside, [10, 90], axis=0)
    # 跨越投影、水波或云层时，填平角标会截断原有明暗变化。
    # 接近白色的底图上，几级灰度差就能留下明显的平行线。
    limit = 3 if lo.min() > 240 / 255 else 18
    if (hi - lo).max() > limit / 255:
        return None
    # 纸纹、地毯、浅色棋盘格看起来接近纯色，但填平后会留下可见的空白。
    ring = (distance > 3) & (distance <= 9)
    gray = cv2.cvtColor(source, cv2.COLOR_RGB2GRAY)
    texture = gray - cv2.GaussianBlur(gray, (0, 0), 2)
    # 浅色投影也会让网络报出很大的差异。没有清晰笔画时不截断投影。
    if np.percentile(np.abs(texture[region]), 98) < 9 / 255:
        return None
    if not ring.any() or np.std(texture[ring]) > 1 / 255:
        return None
    # 外扩部分也可能包含模型刻意保留的配图线条。
    detail = repaired - cv2.GaussianBlur(repaired, (0, 0), 2)
    if np.any((mask > 0) & ~region & (np.abs(detail).max(axis=2) > .10)):
        return None
    # 避开从边缘伸入的物体。原网络和背景估计都认不出的颜色不覆盖。
    background = np.median(outside, axis=0)
    diff = np.abs(repaired - background).max(axis=2)
    if np.count_nonzero((diff > .22) & (mask > 0)) > max(2, mask.sum() * .01):
        return None
    mask[diff > .22] = 0
    # 从大到小插值，让两侧渐变在中间自然过渡，避免逐行复制留下接缝。
    pixels = np.where((diff > .22)[..., None], background, source)
    patch = np.where(mask[..., None] > 0, background, pixels)
    radius = max(1, (y.max() - y.min() + 2 * pad) // 2)
    while radius:
        for _ in range(3):
            smooth = cv2.blur(patch, (2 * radius + 1,) * 2)
            patch[mask > 0] = smooth[mask > 0]
        radius //= 2
    # 用原图中未被遮住的像素，避免给平滑底色留下矩形边缘。
    weight = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
    weight = np.clip(weight / max(1, pad * .6), 0, 1)
    weight[region & (mask > 0)] = 1
    return source + (patch - source) * weight[..., None]


def protect(original, clean, mask):
    """逐块放行安全的角标修复，连同插值产生的半透明边缘一起保留或撤回。"""
    radius = max(2, round(max(mask.shape) * .01))
    support = (mask > 0).astype(np.uint8)
    grouped = cv2.dilate(support, np.ones((2 * radius + 1,) * 2, np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
    result = original
    for index, (x, y, w, h, _) in enumerate(stats[1:], 1):
        box = np.s_[y:y + h, x:x + w]
        region = (labels[box] == index) & (support[box] > 0)
        dx, dy, width, height = cv2.boundingRect(region.astype(np.uint8))
        bounds = (x + dx, y + dy, width, height)
        if _safe(original[box], clean[box], region, bounds, mask.shape):
            if height < 5:
                if result is original:
                    result = original.copy()
                result[box][region] = clean[box][region]
                continue
            pad = max(2, round(mask.shape[1] * .015))
            area = np.s_[max(0, y - pad * 2):y + h + pad * 2, max(0, x - pad * 2):x + w + pad * 2]
            fill = _fill(original[area], clean[area], (labels[area] == index) & (support[area] > 0), pad)
            if fill is None:
                continue
            if result is original:
                result = original.copy()
            changed = np.any(fill != original[area], axis=2)
            result[area][changed] = fill[changed]
    return result
