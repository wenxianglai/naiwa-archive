"""在遮挡周围寻找与网络预测轮廓匹配的原图纹理。"""

import cv2  # type: ignore[import-not-found]
import numpy as np


def _smooth(image, holes, width):
    # 逐层从边界内插，避免借到掩膜另一侧的字影。
    edge = cv2.dilate(holes.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~holes
    if not edge.any():
        return image.copy()
    weight = edge.astype(np.float32)
    level = image * weight[..., None]
    # 只使用紧邻遮罩的像素，避免把稍远处的字幕、影子带到边缘。
    shrink = max(1, width // 8)
    size = (max(1, image.shape[1] // shrink), max(1, len(image) // shrink))

    def smooth(values):
        down = cv2.resize(values, size, interpolation=cv2.INTER_AREA)
        return cv2.resize(cv2.GaussianBlur(down, (0, 0), 3), image.shape[1::-1])

    color = image.copy()
    color[holes] = (smooth(level) / np.maximum(smooth(weight)[..., None], 0.00001))[holes]
    for _ in range(5):
        color[holes] = cv2.blur(color, (3, 3))[holes]
    return color


def _quilt(source, guide, region, scale):
    # 按原图纹理取整块，由外向内填补。优先对齐已知像素，模型预测只引导轮廓。
    r = max(6, round(11 * scale))
    step = max(2, r // 4)
    gy, gx = np.mgrid[: len(source), : source.shape[1]]
    edge = np.minimum.reduce([gy, gx, gy[::-1], gx[:, ::-1]]) >= r
    distance = cv2.distanceTransform((~region).astype(np.uint8), cv2.DIST_C, 3)
    sy, sx = np.where((distance > r + 3) & edge & (gy % step == 0) & (gx % step == 0))
    ty, tx = np.where((distance <= r * 0.81) & edge & ((gy - r) % r == 0) & ((gx - r) % r == 0))
    if len(sx) < 10 or len(tx) == 0:
        return guide
    current = guide.copy()
    context = cv2.GaussianBlur(source, (0, 0), max(1.0, r * 0.15))
    grid = np.linspace(-r + 1, r - 1, 7).round().astype(np.int32)
    ly, lx = np.meshgrid(grid, grid)
    ly, lx = ly.ravel(), lx.ravel()
    candidates = context[sy[:, None] + ly, sx[:, None] + lx].reshape(len(sx), -1)
    squares = candidates * candidates
    # 仅比较底色会优先选中没有纹理的平块。用遮挡周边的细节强度约束候选，
    # 排除水印及其高斯滤波影响范围，避免把白字当成底纹。
    grain = np.minimum(abs(source - context).max(2), .08)
    known = (distance > max(3, r // 2)).astype(np.float32)
    support = (r * 6 + 1,) * 2
    nearby = cv2.blur(grain * known, support) / np.maximum(cv2.blur(known, support), .01)
    texture = cv2.blur(grain, (2 * r + 1,) * 2)[sy, sx]
    reused = np.zeros_like(texture)
    iy, ix = np.ogrid[-r : r + 1, -r : r + 1]
    mix = np.clip(2.55 - np.maximum(abs(ix), abs(iy)) / r * 2.65, 0, 1).astype(np.float32)
    filled = (~region).astype(np.float32)
    available = cv2.blur(filled, (r * 2 + 1,) * 2)[ty, tx]
    for i in np.argsort(-available):
        y, x = ty[i], tx[i]
        target = np.s_[y - r : y + r + 1, x - r : x + r + 1]
        if filled[target].min() >= 0.99:
            continue
        small = cv2.GaussianBlur(current[target], (0, 0), max(1.0, r * 0.15))
        vector = small[ly + r, lx + r].ravel()
        weight = np.repeat(0.14 + 0.86 * filled[y + ly, x + lx], 3)
        # 加权平方距离省去目标自身的常数项，以免逐块分配候选矩阵。
        cost = cv2.gemm(squares, weight[:, None], 1, None, 0).ravel()
        cost -= 2 * cv2.gemm(candidates, (weight * vector)[:, None], 1, None, 0).ravel()
        cost += weight.sum() * (8 * (texture - nearby[y, x]) ** 2 + reused)
        cost += 0.000002 * ((sy - y) ** 2 + (sx - x) ** 2) / scale**2
        j = np.argmin(cost)
        a, c = sy[j], sx[j]
        # 同一小块连续贴到相邻位置时，孤立的高光会排成规则的点线。
        reused[(sy - a) ** 2 + (sx - c) ** 2 < r ** 2] += .0008
        donor = source[a - r : a + r + 1, c - r : c + r + 1]
        delta = small - context[a - r : a + r + 1, c - r : c + r + 1]
        # 仅校正底色。差异大的边界保留原有轮廓，避免把别处的字幕带进来。
        correction = cv2.GaussianBlur(delta, (0, 0), r * 0.5)
        candidate = np.clip(donor + 0.90 * correction, 0, 1)
        # 细颗粒附近的亮点可能来自不相关的反光或字幕，不让它们盖过预测轮廓。
        limit = np.maximum(.012, 4 * nearby[target])[..., None]
        candidate = np.clip(candidate, current[target] - limit, current[target] + limit)
        confidence = 1 / (1 + (np.abs(delta).max(2) / 0.22) ** 4)
        blend = mix * (1 - filled[target]) * confidence
        current[target] += blend[..., None] * (candidate - current[target])
        filled[target] += blend
    return current


def finish(source, patch, stamp, account, s):
    merged = stamp if account is None else stamp | account
    radius = max(1, round(3 * s))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
    band = cv2.dilate(merged.astype(np.uint8), kernel).astype(bool) & ~merged
    if not np.any(band):
        return
    mean = cv2.GaussianBlur(source, (0, 0), max(1.0, 1.4 * s))
    detail = abs(source - mean).max(2)
    smooth = np.median(detail[band])
    # 字影外的第二圈才接近底图的实际颗粒强度，紧邻字形会量到压缩噪声。
    distance = cv2.distanceTransform((~merged).astype(np.uint8), cv2.DIST_L2, 5)
    ring = (distance > 6 * s) & (distance < 11 * s)
    grain, contrast = np.percentile(detail[ring], [50, 90]) if ring.any() else (0., 0.)
    # 渐变色上的压缩色斑会超出掩膜。只在内外两圈都没有明显轮廓时扩大插值。
    if (ring.any() and contrast < .007 and smooth > max(.004, 2 * grain)
            and np.ptp(source[ring], axis=0).max() < .15
            and np.ptp(source[(distance > 0) & (distance <= 6 * s)], axis=0).max() < .21):
        full = distance < 7 * s
        patch[full] = _smooth(source, full, round(32 * s))[full]
        return
    # 浅底压缩后字影会伸出二值模板，背景无结构时连同外侧灰边一起插值。
    spread = np.ptp(source[band], axis=0).max()
    pale = source[band].min() > 0.91 and spread < 0.032
    if spread < 0.095 and (smooth < 0.004 or pale):
        full = merged | band
        if np.all(source[band] > 0.88):
            halo = cv2.dilate(full.astype(np.uint8), kernel).astype(bool)
            if np.all(source[halo & ~full] > 0.86):
                full = halo
        edge = cv2.dilate(full.astype(np.uint8), kernel).astype(bool) & ~full
        if not edge.any() or np.ptp(source[edge], axis=0).max() > 0.13:
            return
        clear = _smooth(source, full, round(32 * s))
        write = full if np.min(source[band]) > 0.84 else merged
        patch[write] = np.clip(clear[write], source[edge].min(0), source[edge].max(0))
        return
    # 重叠的两组文字会在重建结果中留下白色碎片，按周围底色消除。
    if account is not None and account.any() and np.count_nonzero(np.any(account, axis=1)) > 32 * s:
        clear = _smooth(source, merged, round(38 * s))
        delta = patch - clear
        p = cv2.GaussianBlur(delta, (0, 0), 4 * s)
        patch[account] = np.clip(clear + 0.55 * p, 0, 1)[account]
    if smooth < 0.0025:
        # 平滑渐变中保留跨过账号的物体边缘，仅消除低对比度颗粒。
        if account is not None and account.any():
            roi = cv2.bilateralFilter(patch, 0, 0.08, max(1.0, 4 * s))
            patch[account] = roi[account]
        return
    guide = patch.copy()
    denoised = cv2.GaussianBlur(guide, (0, 0), max(1.0, 2.2 * s))
    guide[merged] = denoised[merged]
    matched = _quilt(source, guide, merged, s)
    # 草叶、碎雪等密集颗粒需要更多原图细节，单条高反差轮廓仍以模型预测为主。
    mix = .55 + np.clip((grain - .006) * 21, 0, .32) if contrast > .02 else .55
    patch[merged] = mix * matched[merged] + (1 - mix) * patch[merged]
    if contrast > .02:
        # 只在掩膜外缘保留与预测接近的像素，不把账号的字间阴影带回修补区。
        depth = cv2.distanceTransform(merged.astype(np.uint8), cv2.DIST_L2, 5)
        rim = np.clip(1.8 - depth / (3 * s), 0, 1)
        rim[stamp] = np.clip(2 - depth[stamp] / (1.7 * s), 0, 1)
        delta = source[merged] - patch[merged]
        weight = rim[merged] * np.clip(1.55 - abs(delta).max(1) / .14, 0, 1)
        patch[merged] += weight[:, None] * delta
