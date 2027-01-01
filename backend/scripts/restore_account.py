"""仅在平台图标与网络响应吻合时清理右下角的白色标记。"""

import cv2  # type: ignore[import-not-found]
import numpy as np

from .restore_small import _bird, _signal


def _weibo():
    # 以图标和 @ 为锚点，不匹配具体账号。
    shape = np.zeros((33, 62), np.float32)
    cv2.ellipse(shape, (16, 21), (14, 8), -6, 0, 360, 1, -1)
    cv2.fillPoly(
        shape,
        [np.array([(5, 17), (14, 8), (17, 8), (18, 13), (25, 11), (25, 18)], np.int32)],
        1,
    )
    cv2.ellipse(shape, (14, 22), (9, 6), -6, 0, 360, 0, -1)
    cv2.ellipse(shape, (14, 22), (5, 4), -9, 0, 360, 1, -1)
    cv2.circle(shape, (12, 23), 1, 0, -1)
    for r in (5, 9):
        cv2.ellipse(shape, (25, 12), (r, r), 0, -98, 6, 1, 1)
    cv2.ellipse(shape, (50, 17), (9, 9), 0, 42, 390, 1, 1)
    cv2.ellipse(shape, (50, 18), (4, 5), 20, 0, 360, 1, 1)
    cv2.line(shape, (54, 13), (52, 21), 1, 1)
    cv2.line(shape, (52, 21), (57, 22), 1, 1)
    return cv2.GaussianBlur(shape, (3, 3), 0.65)


def _weibo_line(image, support, prediction, scale):
    x, y, w, h = cv2.boundingRect(support)
    right, bottom = image.shape[1] - x - w, len(image) - y - h
    if not (
        22 * scale < h < 46 * scale
        and 4 < w / h < 12
        and min(x, y, right, bottom) > 2
        and max(right, bottom) < h
        and support.sum() > 0.63 * w * h
    ):
        return None

    box = np.s_[y : y + h, x : x + w]
    patch = image[box]
    ink = patch.min(2)
    line = cv2.resize(ink, (round(w * 33 / h), 33))
    score = cv2.matchTemplate(
        _signal(np.pad(line[:, :75], 3)), _signal(_weibo()), cv2.TM_CCORR_NORMED
    )
    if score.max() < 0.46:
        return None

    contrast = ink - prediction[box].min(2)
    white = (ink > 0.58) & (contrast > 0.21)
    if not 0.08 < white[:, 2 * h :].mean() < 0.46:
        return None
    target = np.zeros_like(support)
    target[box] = white | ((ink > 0.35) & (contrast > 0.17))
    pad = max(1, round(h / 10))
    target = cv2.dilate(target, np.ones((2 * pad + 1,) * 2, np.uint8))
    filled = _fill(image, target)
    # 修补水纹时取相邻行的细节，避免大面积涂抹。
    if y > h + 4:
        donor = image[y - h - 4 : y - 4, x : x + w]
        detail = donor - cv2.GaussianBlur(donor, (0, 0), h / 9)
        if np.quantile(np.abs(detail), 0.95) < 0.08:
            smooth = cv2.GaussianBlur(filled[box], (0, 0), 1.3)
            coverage = cv2.GaussianBlur(target[box].astype(np.float32), (0, 0), pad)
            detail = cv2.GaussianBlur(detail, (3, 3), .6)
            repaired = smooth + np.clip(detail, -.035, .035)
            filled[box] += (repaired - filled[box]) * np.minimum(1., 2*coverage)[..., None]
    return np.clip(filled, 0, 1)


def _fill(image, target):
    repaired = cv2.inpaint(
        np.rint(image * 255).astype(np.uint8), target, 4, cv2.INPAINT_NS
    )
    return np.where(target[..., None] > 0, repaired.astype(np.float32) / 255, image)


def _bird_ink():
    # 字号小、背景浅时，网络常只覆盖最后几个字。按图标位置补齐整行笔画。
    ink = np.zeros((53, 176), np.uint8)
    ink[:, :82] = _bird() > 0.22
    lines = [
        [(78, 12), (101, 12)],
        [(75, 23), (104, 23)],
        [(87, 24), (79, 43), (100, 41)],
        [(96, 32), (102, 44)],
        [(112, 10), (108, 16)],
        [(120, 8), (120, 16)],
        [(127, 10), (134, 15)],
        [(131, 12), (108, 24)],
        [(114, 23), (114, 44)],
        [(124, 22), (124, 44)],
        *[[(114, y), (134, y)] for y in (25, 31, 37, 43)],
        [(142, 44), (151, 10), (160, 44)],
        [(146, 33), (157, 33)],
        [(167, 10), (167, 44)],
    ]
    cv2.polylines(ink, [np.array(line, np.int32) for line in lines], False, 1, 4)
    return cv2.dilate(ink, np.ones((7, 7), np.uint8))


def _fill_lines(image, target):
    # 沿多个方向搜索未被覆盖的两端，优先选取颜色连续的方向。
    y, x = np.where(target)
    h, w = target.shape
    weight = np.zeros((len(x), 1), np.float32)
    total = np.zeros((len(x), 3), np.float32)
    good = ~target.astype(bool)
    steps = np.arange(1, max(6, h // 3))
    ix = np.arange(len(x))
    for theta in np.arange(0, np.pi, np.pi / 30):
        dx, dy = np.cos(theta), np.sin(theta)
        xx = np.rint(steps * dx).astype(np.int32)
        yy = np.rint(steps * dy).astype(np.int32)

        def endpoint(sign, xx=xx, yy=yy):
            xx1 = np.clip(x[:, None] + sign * xx, 0, w - 1)
            yy1 = np.clip(y[:, None] + sign * yy, 0, h - 1)
            line = good[yy1, xx1]
            n = np.argmax(line, axis=1)
            value = image[yy1[ix, n], xx1[ix, n]]
            return value, np.where(line.any(1), n + 1, 1000).astype(np.float32)[:, None]

        a, da = endpoint(1)
        b, db = endpoint(-1)
        delta = (np.abs(a - b)).max(1, keepdims=True)
        wt = 1 / ((0.025 + delta) ** 2 * (da + db) ** 1.5)
        total += wt * ((a * db + b * da) / (da + db))
        weight += wt
    out = image.copy()
    out[y, x] = total / weight
    return out


def _bird_line(image, support):
    if len(image) < 80:
        return None
    crop = cv2.resize(image, (250, 115))
    gray = crop.min(2)
    region = cv2.resize(support, (250, 115))
    if region[34:70, 83:207].mean() < 0.12:
        return None
    signal = _signal(gray)
    scores = cv2.matchTemplate(signal, _signal(_bird()[:, :40]), cv2.TM_CCORR_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if (
        score < 0.58
        or abs(x - 38) > 5
        or abs(y - 25) > 5
        or signal[y : y + 53, x : x + 40].std() < 0.005
    ):
        return None
    # 斜线有时穿过后半个字，单独校验“小”的前两笔。
    strokes = signal[y : y + 53, x + 42 : x + 62]
    letter = _signal(_bird())[:, 42:62]
    if cv2.matchTemplate(strokes, letter, cv2.TM_CCORR_NORMED)[0, 0] < 0.36:
        return None
    target = np.zeros_like(gray)
    target[y : y + 53, x : x + 176] = _bird_ink()

    # 朱印和墨迹保留原色。
    r, g, b = cv2.split(crop)
    red = ((r - g > 0.055) & (r - g > 1.25 * (g - b))).astype(np.uint8)
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    protected = False
    for u, v, w, h, n in cv2.connectedComponentsWithStats(red)[2][1:]:
        if n >= 24:
            protected = True
            target[v : v + h, u : u + w] = 0
    out = _fill_lines(crop, target.astype(np.uint8))
    # 只有留白两端都能追踪到同一直线时，沿它连接被白字截断的深色细边。
    rows, cols = np.indices(gray.shape, dtype=np.float32)
    edge = np.diff(gray, axis=1)
    ix = np.argmax(edge[:, 64:184], axis=1) + 64
    anchors = ((rows[:, 0] < y-1) | (rows[:, 0] > y+54)) & (edge[np.arange(len(ix)), ix] > .10)
    if anchors[:y].sum() >= 12 and anchors[y+54:].sum() >= 12:
        slope, intercept = np.polyfit(rows[anchors, 0], ix[anchors], 1)
        axis = cols - np.float32(slope) * rows
        if .2 < abs(slope) < 1.6 and np.std(ix[anchors] - slope*rows[anchors, 0]) < .9:
            first, last = float(y-3), float(y+55)

            def sample(row):
                return cv2.remap(crop, (axis + slope*row).astype(np.float32), np.full_like(rows, row),
                                 cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

            top, bottom = sample(first), sample(last)
            t = np.clip((rows-first)/(last-first), 0, 1)[..., None]
            weight = np.clip((10 - abs(axis-intercept))/4, 0, 1)[..., None]
            out += weight * (top + (bottom-top)*t - out)
            # 若浅色边带的另一侧也连续，沿其曲线重建细线，避免只填字形造成断续。
            far = (gray < .7) & (axis > intercept + 17)
            valid = far.any(1)
            if valid.mean() > .95 and not protected:
                left = np.argmax(far, 1)
                path = np.polyval(np.polyfit(rows[valid, 0], left[valid], 2), rows[:, 0])
                gap = path - slope*rows[:, 0] - intercept
                if (np.percentile(abs(path[valid] - left[valid]), 90) < 3 and gap.min() > 26
                        and gap.max() < 102 and np.max(abs(np.diff(path))) < 2):
                    offset = cols - path[:, None].astype(np.float32)

                    def follow(row):
                        return cv2.remap(crop, offset + np.float32(path[int(row)]), np.full_like(rows, row),
                                         cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

                    line = (1-t) * follow(first) + t * follow(last)
                    mix = np.clip(np.minimum(16 + offset, 29 - offset)/6, 0, 1)
                    mix *= np.clip(np.minimum(rows-first, last-rows)/10, 0, 1)
                    mix *= np.clip((x+177-cols)/5, 0, 1)
                    out += mix[..., None]*(line-out)
                    target[mix > 0] = 1
                    # 借用留白上方的细纹，避免抹平小图标所在的纸面。
                    sample_y = np.mod(rows + .3*cols, first-2)
                    grain = crop - cv2.GaussianBlur(crop, (0, 0), 2)
                    detail = cv2.remap(grain, cols, sample_y, cv2.INTER_LINEAR)
                    weight = np.clip((intercept - 9 - axis) / 14, 0, 1)
                    out += weight[..., None] * np.clip(detail, -.026, .026)
    dims = image.shape[:2][::-1]
    out = cv2.resize(out, dims)
    covered = cv2.resize(target, dims, interpolation=cv2.INTER_NEAREST) > 0
    preserve = np.clip((out.mean(2) - image.mean(2) - 0.022) * 30, 0, 1)
    return np.where(
        covered[..., None], out + preserve[..., None] * (image - out), image
    )


def account(original, mask, prediction):
    side = min(mask.shape)
    if side < 400:
        return None
    scale = side / 900
    box = np.s_[-round(90 * scale) :, -round(440 * scale) :]
    support = (mask[box] > 0.5).astype(np.uint8)
    if not support.any():
        return None
    result = _weibo_line(original[box], support, prediction[box], scale)
    if result is not None:
        return box, result
    unit = side / 1280
    box = np.s_[-round(115 * unit) :, -round(250 * unit) :]
    result = _bird_line(original[box], (mask[box] > 0.5).astype(np.uint8))
    return (box, result) if result is not None else None
