"""按日期分隔点、数字排列和题签形状识别两种手写落款。"""


def _marks(original):
    import cv2  # type: ignore[import-not-found]
    import numpy as np

    side = min(original.shape[:2])
    if side < 480:
        return
    width = side // 4
    for gold in (True, False):
        height = round(side * (.19 if gold else .055))
        corner = (slice(0, height) if gold else slice(-height, None), slice(-width, None))
        tile = original[corner]
        ink = tile[..., 0] - tile[..., 2] > .14 if gold else tile.min(2) > .49
        if not .035 < ink.mean() < .16:
            continue
        mask = ink.astype(np.uint8)
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        parts = stats[1:][stats[1:, 4] > width * height * .0002]
        if len(parts) < 6 or len(parts) > 16:
            continue
        if gold:
            # 上排有贯穿题签宽度的长挑，下面依次为四位年、点、月、点、日。
            if not any(w > .7 * width and h > .5 * height for _, _, w, h, _ in parts):
                continue
            parts = parts[parts[:, 1] > height * .5]
            if len(parts) not in (8, 9, 10):
                continue
        elif len(parts) != 6:
            continue
        x, y, w, h, _ = parts[parts[:, 0].argsort()].T
        if (x[1:] < x[:-1] + w[:-1]).any() or np.ptp(y + h) > height * .26:
            continue
        dots = np.flatnonzero(h < np.median(h) * .4).tolist()
        if gold:
            if dots not in ([4, 6], [4, 7]) or w.max() > width * .13:
                continue
            if np.ptp(y + h) > height * .12 or y[0] - y[-1] < height * .1:
                continue
        else:
            # 年份末位和月份各有一个圈。月日之间留有一个低于字心的点。
            if dots != [4] or y[4] < height * .55 or min(w[0], w[3], w[5]) < width * .08:
                continue
            if min(x[3] - x[2] - w[2], x[5] - x[4] - w[4]) < width * .04:
                continue
            if max(w[1], w[2]) > .08 * width or y[0] - y[2] < .1 * height:
                continue
            _, _, holes, centers = cv2.connectedComponentsWithStats(1 - mask)
            loops = centers[(holes[:, 4] > width * height * .0006) & (holes[:, 0] > 0), 0]
            if not all(((loops > x[i]) & (loops < x[i] + w[i])).any() for i in (2, 3)):
                continue
        yield corner, mask, gold


def dated(original) -> bool:
    return next(_marks(original), None) is not None


def repair_date(original, clean):
    import cv2
    import numpy as np

    for corner, mask, gold in _marks(original):
        # 白字下方常有交错的草叶轮廓，保留原图交给复检。
        if not gold:
            return original
        height, width = mask.shape
        radius = max(3, round(width * .02))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
        halo = cv2.dilate(mask, kernel)
        tile = clean[corner]
        if halo.mean() > .5 or np.ptp(tile[halo == 0], axis=0).max() > .28:
            continue
        # 只修补金字和压缩产生的彩边。取左邻暗部的细纹，避免出现平滑的字形。
        donor = original[:height, -width - (width + 1) // 2:-width]
        texture = donor - cv2.GaussianBlur(donor, (0, 0), radius / 2)
        if np.abs(texture).max() > .12:
            continue
        texture = np.tile(texture, (1, 2, 1))[:, :width]
        fill = cv2.inpaint(np.rint(tile * 255).astype(np.uint8), halo, radius, cv2.INPAINT_NS)
        clean = clean.copy()
        clean[corner][halo > 0] = np.clip(fill / np.float32(255) + texture, 0, 1)[halo > 0]
    return clean
