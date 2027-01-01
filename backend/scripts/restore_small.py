"""小尺寸角标。只修补字形和网络响应能相互验证的局部。"""

import cv2  # type: ignore[import-not-found]
import numpy as np


def _bird():
    # 图标的圆孔与“小”字有固定间距，用两处独立特征排除普通字幕。
    shape = np.zeros((53, 82), np.float32)
    outline = [
        (5, 48),
        (5, 17),
        (7, 11),
        (12, 6),
        (17, 5),
        (36, 5),
        (32, 10),
        (32, 37),
        (29, 43),
        (23, 48),
    ]
    cv2.fillPoly(shape, [np.array(outline, np.int32)], 1)
    cv2.circle(shape, (19, 19), 7, 0, -1)
    cv2.ellipse(shape, (19, 19), (4, 4), 0, -90, 90, 1, -1)
    for start, end in [
        ((50, 17), (46, 37)),
        ((58, 10), (58, 44)),
        ((58, 44), (50, 44)),
        ((66, 17), (70, 37)),
    ]:
        cv2.line(shape, start, end, 1, 3)
    return cv2.GaussianBlur(shape, (5, 5), 1)


def _signal(image):
    return image - cv2.GaussianBlur(image, (0, 0), 2)


def _capsule(image, support, scale):
    x, y, w, h = cv2.boundingRect(support)
    right, bottom = image.shape[1] - x - w, len(image) - y - h
    if not (
        26 * scale <= w <= 60 * scale
        and 16 * scale <= h <= 26 * scale
        and 2 * scale <= right <= 8 * scale
        and 0 <= bottom <= 8 * scale
        and 1.25 <= w / h <= (2.25 if bottom else 3.2)
        and 0.63 < support.sum() / (w * h) < 0.97
        and cv2.connectedComponents(support)[0] == 2
    ):
        return None
    # 极淡的左侧圆弧常落在掩膜外。沿列保留原有明暗过渡，不越过右侧边框。
    end = min(len(image), y + h + h // 6 + 1)
    area = np.s_[y - max(2, h // 5) : end, x - h // 2 : x + w]
    patch = image[area]
    if np.ptp(patch, axis=(0, 1)).max() > 0.15 or np.abs(patch[0] - patch[-1]).max() > 0.055:
        return None
    if bottom:
        t = np.linspace(0, 1, len(patch), dtype=np.float32)[:, None, None]
        base = (1 - t) * patch[0] + t * patch[-1]
    else:
        # 贴底截断时没有下边界，只接受近白底的浅灰字。
        if patch.min() < 0.96 or patch[0].min() < 0.98:
            return None
        base = patch[:1]
    inside = support[area].astype(bool)
    signal = (patch - base).mean(axis=2)
    ink = signal[inside] if bottom else -signal[inside]
    if ink.std() < 0.005 or ink.mean() < max(0.007, 3 * np.abs(signal[~inside]).mean()):
        return None
    return area, base


def small(original, mask):
    side = min(mask.shape)
    if side < 240:
        return None
    s = side / 900
    area = np.s_[: round(96 * s), : round(90 * s)]
    x, y, w, h = cv2.boundingRect((mask[area] > 0.5).astype(np.uint8))
    if x == y == 0 and 45 * s <= w <= 72 * s and 55 * s <= h <= 80 * s:
        # 左缘截断的浅灰标签，外沿必须仍是干净的白底。
        patch = original[area]
        edge = np.concatenate((patch[-4:].reshape(-1, 3), patch[:, -4:].reshape(-1, 3)))
        if (
            edge.min() > 0.98
            and patch.min() > 0.85
            and np.ptp(patch, axis=2).max() < 0.02
            and patch[:h, :w].std() > 0.01
            and np.mean(mask[:h, :w] > 0.5) > 0.7
        ):
            return "clipped", area
    corner = np.s_[-round(120 * s) :, -round(285 * s) :]
    support = (mask[corner] > 0.5).astype(np.uint8)
    if np.mean(support) < 0.062:
        capsule = _capsule(original[corner], support, s)
        if capsule and np.count_nonzero(mask > 0.5) == support.sum():
            return "capsule", (corner, *capsule)
        return None
    image = original[corner]
    if side >= 520:
        field = np.s_[-round(62 * s) : -round(28 * s), -round(146 * s) : -round(30 * s)]
        if support[field].mean() < 0.70:
            return None
        signal = _signal(cv2.resize(image.min(2), (405, 171)))
        pattern = _signal(_bird())
        score = cv2.matchTemplate(signal, pattern, cv2.TM_CCORR_NORMED)
        _, best, _, (x, y) = cv2.minMaxLoc(score)
        if (
            best > 0.53
            and abs(405 - x - 212) <= 7
            and abs(171 - y - 90) <= 7
            and signal[y : y + 53, x : x + 82].std() > 0.006
        ):
            unit = side / 1280
            return "bird", np.s_[
                -round((171 - y) * unit) : -round((171 - y - 53) * unit),
                -round((405 - x) * unit) : -round((405 - x - 176) * unit),
            ]
        return None
    # 小图上的双行账号，右侧白底上的角标几乎没有对比度。
    _, _, boxes, _ = cv2.connectedComponentsWithStats(support)
    if len(boxes) != 3:
        return None
    a, b = sorted(boxes[1:], key=lambda box: box[1])
    x, y, w, h, n = b
    u, v, width, height, count = a
    if not (
        63 * s < width < 85 * s
        and 34 * s < height < 49 * s
        and count > 0.7 * width * height
        and 205 * s < w < 249 * s
        and 25 * s < h < 39 * s
        and n > 0.7 * w * h
        and abs(u + width - x - w) <= 4 * s
        and 0 <= y - v - height <= 10 * s
        and 12 * s < len(image) - y - h < 25 * s
        and 12 * s < image.shape[1] - x - w < 25 * s
    ):
        return None
    if image[v:y, u : u + width].min() < 0.95 or image[y : y + h, x : x + w].min() > 0.85:
        return None
    pad = max(1, round(4 * s))
    if v < pad + 2:
        return None
    top, end = y - pad, y + h + pad
    stripe = image[:, x - pad : x + w + pad]
    if (
        min(x, top, image.shape[1] - x - w, len(image) - end) < 2 * pad
        or np.quantile(np.abs(stripe[top - 1] - stripe[end]), 0.95) > 0.09
        or _signal(stripe[y : y + h, : w // 3, 2]).std() < 0.022
    ):
        return None
    return "paired", (
        corner,
        np.s_[v - pad : y, u - pad : u + width + pad],
        np.s_[top:end, x - pad : x + w + pad],
    )


def repair_small(original, clean, mask, mark):
    name, area = mark
    result = original.copy()
    if name == "clipped":
        result[area] = np.median(original[area][-4:], axis=(0, 1))
    elif name == "capsule":
        corner, box, base = area
        result[corner][box] = base
    elif name == "paired":
        corner, logo, line = area
        patch = result[corner]
        patch[logo] = np.median(patch[logo[0].start - 2 : logo[0].start, logo[1]], axis=(0, 1))
        top, columns = line
        t = np.arange(1, top.stop - top.start + 1, dtype=np.float32)[:, None, None] / (
            top.stop - top.start + 1
        )
        patch[line] = (1 - t) * patch[top.start - 1, columns] + t * patch[top.stop, columns]
    else:
        _restore_bird(result, clean, area)
    return result


def _restore_bird(result, clean, area):
    rows, cols = area
    h, w = result[area].shape[:2]
    pad = max(2, round(h / 8))
    corner = np.s_[
        rows.start - 2 * pad : rows.stop + 2 * pad, cols.start - 2 * pad : cols.stop + 2 * pad
    ]
    patch = result[corner]
    border = cv2.GaussianBlur(patch, (5, 5), 1)[pad:-pad, pad:-pad]
    upper, lower = border[0], border[-1]
    # 四边共同约束缓慢变化的光影，消除左右两端的接缝。
    v = np.linspace(0, 1, len(border), dtype=np.float32)[:, None, None]
    u = np.linspace(0, 1, border.shape[1], dtype=np.float32)[None, :, None]
    base = (1 - v) * upper + v * lower
    base += (1 - u) * (border[:, :1] - base[:, :1]) + u * (border[:, -1:] - base[:, -1:])
    if np.ptp(np.vstack((upper, lower)), axis=0).max() < 0.2:
        patch[pad:-pad, pad:-pad] = np.clip(base, 0, 1)
        return
    # 光带穿过文字时沿用网络重建的轮廓。只有纯色图标附近仍用上下插值。
    region = np.s_[2 * pad : -2 * pad, 2 * pad : -2 * pad]
    proposal = patch.copy()
    proposal[region] = clean[area]
    proposal = cv2.GaussianBlur(proposal, (0, 0), h / 13)
    if np.ptp(np.vstack((upper, lower))[:, : w // 4], axis=0).max() < 0.29:
        weight = np.clip((0.34 - u) * 10, 0, 1)
        inside = proposal[pad:-pad, pad:-pad]
        inside += weight * (np.clip(base, 0, 1) - inside)
    blend = np.zeros(patch.shape[:2], np.float32)
    blend[region] = 1
    blend = cv2.GaussianBlur(blend, (0, 0), max(0.8, pad / 3))
    patch += blend[..., None] * (proposal - patch)
