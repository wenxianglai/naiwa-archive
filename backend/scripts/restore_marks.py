"""补查贴边生成标记、独立群号和倾斜的小号白字。"""

import cv2  # type: ignore[import-not-found]
import numpy as np


def clipped(original, mask):
    # 右侧被裁掉的浅底生成标记。要求边缘平滑、底边留白，并有多组亮笔画。
    h, w = mask.shape
    side = min(h, w)
    span = round(.09 * side)
    x, y, width, height = cv2.boundingRect((mask[-span:, -3*span:] > .5).astype(np.uint8))
    if (height < 7 or x + width != 3*span or not .11*side < width < .19*side
            or not 2.5 < width/height < 4.5 or span-y-height < 4 or y < 2 or x < 2):
        return None
    top = h-span+y
    region = np.s_[top:top+height, -width:]
    if (mask[region] > .5).mean() < .85:
        return None
    area = np.s_[top-1:top+height+2, -width-1:]
    patch = original[area]
    ends = patch[[0, -1]]
    if ends.min() < .65 or np.ptp(ends, axis=1).max() > .06 or np.ptp(patch, axis=2).max() > .09:
        return None
    rows = np.linspace(0, 1, len(patch), dtype=np.float32)[:, None, None]
    fill = (1-rows)*ends[0] + rows*ends[1]
    delta = (patch - fill).mean(2)
    peaks = (delta > .06).sum(0) >= .22*height
    if not .22 < peaks.mean() < .82 or (np.diff(peaks.astype(np.int8)) > 0).sum() < 3:
        return None
    return area, cv2.GaussianBlur(fill, (7, 1), 2)


def group_number(original, mask):
    # 独立于主体的底栏，左侧为方形汉字，右侧为等间距长号码。
    # 仅在网络覆盖前缀且纸张上下都有留白时处理。保留两侧装饰。
    h, w = mask.shape
    if w < h or h < 320:
        return None
    depth = round(h * .15)
    if not np.any(mask[-depth:, w//4:w//2] > .5):
        return None
    strip = original[-depth:]
    ink = strip.max(2) < .56
    active = np.flatnonzero(ink.sum(0) > .045*depth)
    if not len(active):
        return None
    left, right = active[0], active[-1]+1
    if not (.40*w < right-left < .68*w and abs(left+right-w) < .05*w):
        return None
    _, y, _, height = cv2.boundingRect(ink[:, left:right].astype(np.uint8))
    pad = max(4, height//7)
    if height < .3*depth or y < pad + 3 or y + height + pad > depth - 4:
        return None
    text = ink[y:y+height, left:right]
    starts, stops = np.flatnonzero(np.diff(np.pad(text.any(0).astype(np.int8), 1))).reshape(-1, 2).T
    widths = (stops - starts) / height
    digits = np.flatnonzero(widths < .66)
    if not len(digits) or not 3 <= digits[0] <= 8:
        return None
    split = digits[0]
    count = len(starts)-split
    if (not 7 <= count <= 12 or np.any(widths[split:] < .22) or np.any(widths[split:] > .66)
            or np.any(widths[:split] > 1.15) or np.std(np.diff(starts[split:])) > .08*height):
        return None
    pos = h-depth+y
    if np.mean(mask[pos:pos+height, left:left+starts[split]] > .5) < .12:
        return None
    box = np.s_[pos-pad:pos+height+pad, left-pad:right+pad]
    patch = original[box]
    ink_mask = cv2.dilate((patch.max(2) < .75).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    paper = patch[~ink_mask]
    if len(paper) < .25*ink_mask.size or paper.min() < .7 or paper.std(0).max() > .04:
        return None
    if np.min(patch[0]) < .7 or np.min(patch[-1]) < .7:
        return None
    # 从紧邻的空白纸面平移纹理。逐笔替换会把字形保留在明暗交界处。
    source = original[pos+height+pad+2:, left-pad:right+pad][:, ::-1]
    if len(source)*2 < len(patch) or source.min() < .7:
        return None
    # 两段纸纹错位接续，避免镜面折痕被识别成一排笔画。
    texture = source[:len(patch)].copy()
    if len(source) < len(patch):
        shifted = np.roll(source, round(.65*len(source)), axis=1)
        overlap = min(pad, 2*len(source)-len(patch))
        if overlap:
            alpha = np.linspace(0, 1, overlap, dtype=np.float32)[:, None, None]
            texture[-overlap:] += alpha * (shifted[:overlap] - texture[-overlap:])
        texture = np.concatenate([texture, shifted[overlap:]])[:len(patch)]
    # 纸边更暗，直接贴到正文会形成明显的长方形。仅取纹理，用上下留白恢复亮度。
    border = np.concatenate([patch[:pad//2], patch[-pad//2:]])
    blank = np.median(border, axis=(0, 1))
    texture = blank + .72 * (texture - cv2.GaussianBlur(texture, (0, 0), pad))
    yy, xx = np.indices(patch.shape[:2], dtype=np.float32)
    margin = np.minimum.reduce([xx, yy, len(patch)-1-yy, patch.shape[1]-1-xx])
    weight = np.clip(margin / (pad-1), 0, 1)[..., None]
    return box, np.clip(patch + weight * (texture-patch), 0, 1)


def tilted(original):
    # 小号账号常贴在画面下方的阴影里。按短边归一化后校验斜率、字距和笔画分布。
    h, w = original.shape[:2]
    side = min(h, w)
    if side < 640 or side < .85*max(h, w):
        return None
    y0 = 3*h//4
    ratio = 1200/side
    gray = cv2.resize(original[y0:, :, 2], None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
    signal = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, np.ones((13, 13), np.uint8))
    strokes = (signal > .22).astype(np.uint8)
    joined = cv2.dilate(strokes, np.ones((4, 10), np.uint8))
    _, labels, boxes, _ = cv2.connectedComponentsWithStats(joined)
    for index, (x, y, a, b, _) in enumerate(boxes[1:], 1):
        if not (80 <= a <= 145 and 15 <= b <= 34 and min(x, y, len(gray)-y-b, gray.shape[1]-x-a) > 12):
            continue
        rect = np.s_[y:y+b, x:x+a]
        ink = (labels[rect] == index) & (strokes[rect] > 0)
        v, u = np.where(ink)
        slope, center = np.polyfit(u, v, 1)
        if not -.20 < slope < -.07:
            continue
        dy = v - center - slope*u
        length = np.ptp(u)+1
        if np.std(dy) > 3.8 or np.ptp(dy) > 14 or not .38 < len(u)/(length*11) < .74:
            continue
        density = np.histogram(u, bins=8)[0] / (length*11/8)
        if density.min() < .23 or density.max() > .89:
            continue
        glyphs = cv2.connectedComponentsWithStats(ink.astype(np.uint8))[2][1:]
        if not 6 <= np.count_nonzero(glyphs[:, 4] > 24) <= 12:
            continue
        # 要求小字在深色到暖色的交界上，排除水平字幕与明亮雨线。
        if gray[rect][ink].mean() < .42 or gray[rect][~ink].mean() > .28:
            continue
        start = int((x-10)/ratio)
        end = int((x+a+10)/ratio)
        top = y0 + int((y-10)/ratio)
        bottom = y0 + int((y+b+10)/ratio)
        area = np.s_[top:bottom, start:end]
        patch = original[area]
        yy, xx = np.indices(patch.shape[:2], dtype=np.float32)
        col = (xx + start)*ratio-x
        offset = (yy+top-y0)*ratio-y-center-slope*col
        extent = np.minimum(np.minimum(col-u.min()+8, u.max()+5-col), np.minimum(10+offset, 13-offset))
        below = (offset > 10) & (offset < 14)
        if not below.any() or np.mean(patch[below, 2]) > .19:
            continue
        weight = np.clip(extent/3, 0, 1)[..., None]
        middle = yy-offset/ratio
        upper, lower = [
            cv2.remap(patch, xx, middle + shift/ratio, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            for shift in (-10, 13)
        ]
        if np.mean(upper[..., 0]-upper[..., 2]) < .15 or upper.mean()-lower.mean() < .10:
            continue
        # 补色向字行内侧逐渐扩散，避免把脚边的亮点拉成长条。
        # 排除压缩引起的孤立亮点，避免将它们沿着账号下缘复制成竖纹。
        span = round(8 / ratio)
        lower = cv2.morphologyEx(lower, cv2.MORPH_OPEN, np.ones((1, 2*span+1), np.uint8))
        distance = np.clip((13 - offset) / 17, 0, 1)[..., None]
        lower += distance * (cv2.GaussianBlur(lower, (0, 0), 6/ratio) - lower)
        upper = cv2.GaussianBlur(upper, (0, 0), 2/ratio)
        blend = np.clip((offset + 9) / 5, 0, 1)[..., None]
        filled = (1-blend)*upper + blend*lower
        return area, patch + weight * (cv2.GaussianBlur(filled, (0, 0), 1.1/ratio)-patch)
    return None
