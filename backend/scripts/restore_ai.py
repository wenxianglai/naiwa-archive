"""按字形恢复右下角的生成标记，保留穿过笔画的轮廓。"""

from functools import lru_cache
from pathlib import Path

import cv2  # type: ignore[import-not-found]
import numpy as np
from PIL import Image


@lru_cache(maxsize=2)
def _stencil(name):
    with Image.open(Path(__file__).with_name(name + ".png")) as image:
        return np.asarray(image, np.float32)


def _gray(image):
    return cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)


def _high(gray):
    return gray - cv2.GaussianBlur(gray, (0, 0), 1.6)


def detect_ai(original, mask):
    # 低对比度的白字只有阴影可见。要求整行都有网络响应，并限定字行的大小和位置。
    s = min(mask.shape) / 900
    if s < .2:
        return None
    area = np.s_[-round(88*s):, -round(200*s):]
    support = mask[area] > 0
    if np.mean(support) < .115:
        return None
    signal = _high(cv2.resize(_gray(original[area]), (200, 88)))
    best: tuple[float, ...] = (.24,)
    for w, h in ((116, 24), (132, 28), (135, 30), (139, 31), (145, 30)):
        text = cv2.resize(_stencil("doubao_stencil"), (w, h), interpolation=cv2.INTER_CUBIC)
        pattern = _high(cv2.GaussianBlur(np.pad(text, 4), (5, 5), .55))[4:-4, 4:-4]
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(signal, pattern, cv2.TM_CCORR_NORMED))
        if score <= best[0] or not (33 <= x <= 60 and 29 <= y <= 47 and x+w <= 189):
            continue
        field = support[round(y*s):round((y+h)*s), round(x*s):round((x+w)*s)]
        if np.mean(field) > .90 and signal[y:y+h, x:x+w].std() > .003:
            best = score, 200-x, 88-y, w, h
    if len(best) > 1:
        return "doubao", *(round(i*s) for i in best[1:])
    return None


def _workbuddy(source):
    # 同版字形含末尾独立的短划。按多个背景上的中位透明度反混色，避免抹平砖缝。
    alpha = _stencil("workbuddy_opacity") / 255
    gray = _gray(source)
    a = _high(alpha)
    if cv2.matchTemplate(_high(gray), a, cv2.TM_CCORR_NORMED)[0, 0] < .44:
        return None
    light = np.clip((gray-alpha) / (1-alpha), 0, 1)
    light = cv2.bilateralFilter(light, 0, .105, 2.3)
    ink = cv2.dilate((alpha > .02).astype(np.uint8), np.ones((5, 5), np.uint8))
    # JPEG 色度通常按半分辨率存储。用邻近未遮挡色度约束反混色后的色偏。
    hue = source-gray[..., None]
    low = cv2.resize(cv2.resize(alpha, (64, 32), interpolation=cv2.INTER_AREA), (128, 64))
    color = cv2.GaussianBlur(hue / (1-low[..., None]), (0, 0), 2.4)
    for i in range(3):
        color[..., i] += cv2.inpaint(hue[..., i], ink, 5, cv2.INPAINT_NS)
    recovered = np.clip(light[..., None] + .5 * color, 0, 1)
    return np.where(ink[..., None] > 0, recovered, source)


def _bridge(patch, top, end, left, right):
    # 对齐上下两条色带。用最相似的位移把倾斜的门缝、裤边等接回原位。
    upper = patch[top-2:top].mean(0)
    lower = patch[end:end+2].mean(0)
    gap = (end-top)//3
    if min(left, patch.shape[1]-right) <= gap:
        gap = min(left, patch.shape[1]-right-1)
    a = upper[left:right]
    errors = [np.abs(a - lower[left+d:right+d]).max(1).mean() for d in range(-gap, gap+1)]
    shift = int(np.argmin(errors)) - gap
    if min(errors) > .070 or np.ptp(a, axis=0).max() < .11:
        return False
    t = np.arange(1, end-top+1, dtype=np.float32)[:, None] / (end-top+1)
    x = np.arange(left, right, dtype=np.float32)[None, :]
    def sample(row, loc):
        i = np.floor(loc).astype(np.int32)
        return row[i] + (row[i+1]-row[i]) * (loc-i)[..., None]
    patch[top:end, left:right] = (sample(upper, x-shift*t)*(1-t[..., None])
                                   + sample(lower, x+shift*(1-t))*t[..., None])
    return True


def repair_ai(original, clean, mask, mark):
    name, right, bottom, w, h = mark
    if name == "workbuddy":
        if (w, h) != (110, 50) or right+7 > mask.shape[1] or bottom+4 > mask.shape[0]:
            return None
        area = np.s_[-bottom-4:, -right-7:]
        source = original[area][:64, :128]
        if source.shape[:2] != (64, 128):
            return None
        healed = _workbuddy(source)
        if healed is None:
            return None
        result = original.copy()
        result[area][:64, :128] = healed
        return result
    if name != "doubao" or h < 5:
        return None
    area = np.s_[-bottom-3*h:, -right-2*h:]
    source = original[area]
    rows, cols = source.shape[:2]
    x, y = cols-right, rows-bottom
    pad = max(2, round(.27*h))
    left, right = x-pad, x+w+pad
    top, end = y-pad, y+h+pad
    if min(left, top, cols-right) < 2:
        return None
    above = _gray(source[y-2*h:y-pad, x:x+w])
    if _high(above).std() > .04:
        return None
    result = original.copy()
    patch = result[area]
    border = np.concatenate((patch[top-2:top, left:right], patch[end:end+2, left:right]), axis=0)
    yy, xx = np.ogrid[:rows, :cols]
    distance = np.hypot(np.maximum(0, np.maximum(x-xx, xx-x-w)), np.maximum(0, np.maximum(y-yy, yy-y-h)))
    ring = patch[(distance > .8*h) & (distance <= 1.05*h)]
    color = np.median(ring, axis=0)
    if color.min() > .975 and np.quantile(border, .25) > .895 and np.quantile(ring, .5) > .986:
        # 白底上的投影有时宽达一整行字高。保留旁边的深色主体和线稿。
        weight = np.clip((1.05*h-distance)/(.4*h), 0, 1)
        weight *= np.clip((source.min(2)-.65)/.10, 0, 1)
        patch += weight[..., None] * (color-patch)
        # 单色图标压在白字下时，色差仍能区分前景与纸白。
        chroma = np.ptp(source, axis=2)
        solid = source[(chroma > .5) & (distance < h)]
        if len(solid) > h and np.max(solid.std(0)) < .09:
            foreground = np.median(solid, axis=0)
            # 压缩后的色度会溢出轮廓。单色图形的长直边由色度边界拟合，
            # 避免把白字造成的局部色差当成笔画上的缺口。
            ink = (chroma > .14 * np.ptp(foreground)).astype(np.uint8)
            radius = max(1, round(.04*h))
            ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((2*radius+1,) * 2, np.uint8))
            contours, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            outline = np.zeros_like(ink)
            edges = [cv2.approxPolyDP(c, min(.09*h, .016*cv2.arcLength(c, True)), True)
                     for c in contours]
            # 只有另一个笔画也落在同一基线上时，才对齐被压缩噪声抬高的端点。
            for edge in edges:
                points = edge[:, 0]
                baseline = points[:, 1].max()
                if np.count_nonzero(points[:, 1] >= baseline - .06*h) >= 3:
                    points[points[:, 1] >= baseline - .16*h, 1] = baseline
            cv2.drawContours(outline, edges, -1, 255, cv2.FILLED, cv2.LINE_AA)
            strength = outline.astype(np.float32) / 255
            blend = np.clip((.24*h-distance) / (.14*h), 0, 1)
            patch += blend[..., None] * (color + (foreground-color) * strength[..., None] - patch)
        return result
    if rows-end < 2:
        return None
    if np.ptp(border, axis=(0, 1)).max() < .16:
        # 除字形外还要覆盖白底上的柔和投影，边缘按距离渐隐。
        p = max(3, round(.82*h))
        if np.abs(border-color).max() < .16:
            weight = np.clip((p-distance)/(.39*h), 0, 1)
            weight *= np.clip((.24-np.abs(patch-color).max(2))/.08, 0, 1)
            weight[distance <= pad] = 1
            # 缓慢变化的光照从字行上下的未遮挡区域延续。
            known = ((distance > .72*h) & (np.abs(patch-color).max(2) < .085)).astype(np.float32)
            def smooth(a):
                return cv2.GaussianBlur(a, (0, 0), h*.58)
            estimate = (smooth(patch*known[..., None])+.002*color)/(smooth(known)[..., None]+.002)
            patch += weight[..., None] * (np.clip(estimate, color-.035, color+.035)-patch)
            return result
    if np.median(np.abs(_high(above))) > .014 and h <= 12:
        # 印刷网点按最接近的相位接上方图案。
        gap = end-top
        band = source[top-3:top, left:right]
        shift = min(range(gap, top-2), key=lambda d: np.abs(source[top-3-d:top-d, left:right]-band).mean())
        donor = source[top-shift:end-shift, left:right]
        if np.abs(donor.mean((0, 1))-border.mean((0, 1))).max() < .04:
            patch[top:end, left:right] = donor
            return result
    if _bridge(patch, top, end, left, right):
        return result
    if np.ptp(border[:2], axis=(0, 1)).max() < .13 and h >= 18:
        # 水面倒影只在下沿出现时，取上方相似的波纹，渐变过渡至倒影。
        shift = round(h*1.65)
        donor = np.roll(source, shift, axis=0)
        if np.abs(donor[top-3:top, left:right]-source[top-3:top, left:right]).mean() > .045:
            return None
        weight = np.clip((.38*h-distance)/(.28*h), 0, 1)
        patch += weight[..., None] * (donor-patch)
        return result
    return None
