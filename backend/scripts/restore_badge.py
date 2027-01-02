"""用角标的字形约束网络掩膜。所有位置按短边 900 像素换算。"""

from functools import lru_cache
from pathlib import Path

import cv2  # type: ignore[import-not-found]
import numpy as np
from PIL import Image

from .restore_ai import detect_ai, repair_ai
from .restore_surface import finish


def _high(gray):
    return gray - cv2.GaussianBlur(gray, (0, 0), 1.6)


@lru_cache(maxsize=4)
def _patterns(name):
    # 二值模板只含平台字形，不含账号和底图。
    with Image.open(Path(__file__).with_name(name + "_stencil.png")) as image:
        mask = np.asarray(image, np.float32)
    factors: tuple[float, ...] = (.66, .91, .96, 1, 1.04, 1.1, 1.26, 1.31, 1.85) if name == "rednote" else (.82, .9, 1, 1.05)
    if name in ("workbuddy", "account"):
        factors = (1.,)
    patterns = []
    for factor in factors:
        stamp = cv2.resize(mask, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
        stamp = cv2.GaussianBlur(np.pad(stamp, 3), (5, 5), .65)
        patterns.append(_high(stamp)[3:-3, 3:-3])
    return patterns


def _match(signal, name):
    best: tuple[float, ...] = (0.,)
    for pattern in _patterns(name):
        scores = cv2.matchTemplate(signal, pattern, cv2.TM_CCORR_NORMED)
        if name == "doubao":
            scores = abs(scores)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        h, w = pattern.shape
        if score > best[0]:
            best = score, x, y, w, h
    return best


def badge(original, mask):
    side = min(original.shape[:2])
    if side < 180:
        return None
    scale = side / 900
    area = original[-round(135 * scale):, -round(214 * scale):]
    gray = cv2.cvtColor(area, cv2.COLOR_RGB2GRAY)
    signal = _high(cv2.resize(gray, (214, 135), interpolation=cv2.INTER_AREA if scale > 1 else cv2.INTER_CUBIC))
    for name, limit in (("rednote", .40), ("doubao", .28), ("workbuddy", .52)):
        match = _match(signal, name)
        if match[0] < limit:
            continue
        _, x, y, w, h = match
        # 小尺寸笔画可能与草叶等纹理相似，要求角落和字形同时吻合。
        if name == "rednote":
            if x < (65 if w > 80 else 88) or (w < 40 and (x < 170 or y < 108 or match[0] < .50)):
                continue
        elif y < 64 or (match[0] < .35 and not (52 <= x <= 63 and 84 <= y <= 91 and w == 138)):
            continue
        region = mask[-round(135 * scale):, -round(214 * scale):]
        support = region[round(y * scale):round((y + h) * scale), round(x * scale):round((x + w) * scale)]
        if match[0] < .5 and np.mean(support > 0) < .6:
            continue
        if signal[y:y + h, x:x + w].std() < .002:
            continue
        return (name, *[round(v * scale) for v in (214 - x, 135 - y, w, h)])
    ai = detect_ai(original, mask)
    if ai:
        return ai
    # 高频细节被白底压平时，核对上下两块掩膜的间距，或贴底的截断胶囊。
    if gray.min() > .91:
        corner = mask[-round(135 * scale):, -round(214 * scale):]
        _, _, boxes, _ = cv2.connectedComponentsWithStats((corner > .5).astype(np.uint8))
        for x, y, w, h, count in boxes[1:]:
            right, bottom = corner.shape[1] - x, corner.shape[0] - y
            if (not 51 <= w / scale <= 76 or not 18 <= (right-w) / scale <= 35
                    or count < .65 * w * h):
                continue
            if (72 < bottom / scale < 97 and 27 < h / scale < 42
                    and np.mean(corner[-round(38 * scale):-round(25 * scale),
                                      -round(192 * scale):-round(40 * scale)] > .5) > .6):
                return "rednote", int(right), int(bottom), int(w), int(h)
            if 19 <= bottom / scale <= 34 and 16 <= h / scale <= 27:
                return "rednote", int(right), int(bottom), int(w), int(h)
    # 上行已擦掉时，仍需单独检查英文账号前缀。
    region = original[-round(90 * scale):, -round(315 * scale):]
    gray = cv2.cvtColor(region, cv2.COLOR_RGB2GRAY)
    line = _high(cv2.resize(gray, (315, 90), interpolation=cv2.INTER_AREA))
    match = _match(line, "account")
    if match[0] > .56:
        _, x, y, w, h = match
        if line[y:y + h, x:x + w].std() > .005:
            return "account", round((315-x)*scale), round((90-y)*scale), round(w*scale), round(h*scale)
    # 白色背景左上角的淡色 AI 标签。只在字行四周也是白底时补齐。
    corner = np.s_[:round(68 * scale), :round(120 * scale)]
    x, y, w, h = cv2.boundingRect((mask[corner] > .5).astype(np.uint8))
    if (x < 3 * scale and 9 * scale < y < 21 * scale and 74 * scale < w <= 120 * scale
            and 24 * scale < h < 43 * scale and original[corner].min() > .84
            and original[corner].std() > .006):
        return "light", 0, 0, round(120 * scale), round(66 * scale)
    return None


def _blend(source, mask, radius):
    # 多尺度插值延续角标两侧的明暗变化。只回写遮挡区域，避免矩形接缝。
    patch = source.copy()
    outside = cv2.dilate(mask.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & ~mask
    patch[mask] = np.median(source[outside], axis=0)
    while radius > 0:
        for _ in range(3):
            smooth = cv2.blur(patch, (2 * radius + 1,) * 2)
            patch[mask] = smooth[mask]
        radius //= 2
    patch[mask] = np.clip(patch[mask], source[outside].min(0), source[outside].max(0))
    return patch


def _texture(source, patch, region, unit, avoid=None):
    # 竖线和竖向色带上下相接时，沿相同列补齐。只对两端颜色相符的列插值。
    y, x = np.where(region)
    if not len(x):
        return
    top, end = y.min(), y.max() + 1
    left, right = x.min(), x.max() + 1
    gap = max(1, round(unit * 2))
    if top < gap or end + gap > len(source):
        return
    above = source[top-gap:top, left:right]
    below = source[end:end+gap, left:right]
    a, b = above.mean(0), below.mean(0)
    error = np.abs(a - b).max(1)
    if np.quantile(error, .95) < .04 and (np.max(a.std(axis=0)) > .05 or error.max() < .02):
        t = ((y - top + 1) / (end - top + 1)).astype(np.float32)[:, None]
        lines = a[x - left] * (1-t) + b[x - left] * t
        # 轮廓可能只在少数列向外凸出。上下两端相同但预测中段不同，保留预测。
        deviation = np.abs(patch[y, x] - lines).max(1)
        weight = np.clip(1.2 - np.maximum(error[x - left], deviation)[:, None] * 8, 0, 1)
        patch[y, x] += weight * (lines - patch[y, x])
        return
    # 用相邻完整区域的高频成分延续颗粒和笔触，不把相邻的轮廓移入底图。
    extent = end - top
    stop = top - gap
    if avoid is not None and avoid.any():
        stop = min(stop, np.nonzero(avoid)[0].min() - gap)
    if stop < extent:
        return
    donor = source[stop-extent:stop, left:right]
    high = donor - cv2.GaussianBlur(donor, (0, 0), max(.8, 2 * unit))
    # 只有笔触密集时才补纹理，不复制独立线条和文字。
    energy = np.abs(high).max(2)
    if np.median(energy) < .006 or np.mean(energy > .15) > .06:
        return
    delta = high[y - top, x - left]
    similarity = np.abs(donor[y - top, x - left] - patch[y, x] - delta).max(1)
    gain = np.clip(1 - similarity * 4, 0, .85)
    limit = min(.12, 2.5 * np.median(energy))
    patch[y, x] = np.clip(patch[y, x] + gain[:, None] * np.clip(delta, -limit, limit), 0, 1)


def repair_badge(original, clean, mask, mark):
    name, right, bottom, w, h = mark
    s = min(mask.shape) / 900
    if name in ("doubao", "workbuddy"):
        ai = repair_ai(original, clean, mask, mark)
        if ai is not None:
            return ai
    if name == "account":
        top, left = mask.shape[0] - bottom, mask.shape[1] - right
        box = np.s_[max(0, top - h):top + 2*h, max(0, left - h):left + 3*w]
        account = mask[box] > 0
        result = original.copy()
        if np.count_nonzero(account) >= .5 * h * w:
            result[box][account] = clean[box][account]
        else:
            # 只剩前缀时网络可能完全不响应，只在平滑背景上沿已确认的字形补色。
            ink = np.zeros(mask.shape, np.uint8)
            ink[top:top+h, left:left+w] = 1
            ink = cv2.dilate(ink[box], np.ones((max(3, h // 3),) * 2, np.uint8)).astype(bool)
            outside = original[box][~ink]
            if not len(outside) or np.ptp(outside, axis=0).max() > .04:
                return original
            result[box] = _blend(original[box], ink, max(1, h // 2))
        return result if np.any(result[box] != original[box]) else original
    if name == "light":
        result = original.copy()
        patch = result[:h * 2, :w + h]
        blank = np.zeros(patch.shape[:2], bool)
        blank[:h, :w] = True
        patch[:] = _blend(patch, blank, h // 2)
        return result
    # 大号角标的账号可能延伸到短边四成处。
    area = np.s_[-round(158 * s):, -round((465 if w > 80*s else 366) * s):]
    source, prediction = original[area], clean[area]
    rows, cols = source.shape[:2]
    x, y = cols - right, rows - bottom
    pad = max(2, round(4 * s))
    yy, xx = np.ogrid[:rows, :cols]
    if name == "rednote":
        # 只补圆角框，下方账号交给网络。保留两行之间的空隙。
        dx = np.maximum(abs(xx - (x + w / 2)) - (w - h) / 2, 0)
        stamp = dx ** 2 + (yy - (y + h / 2)) ** 2 <= (h / 2 + pad + s) ** 2
    else:
        stamp = (xx >= x - pad) & (xx < x + w + pad) & (yy >= y - pad) & (yy < y + h + pad)
    result = original.copy()
    patch = result[area]
    account = None
    if name == "rednote" and y + h + .85 * h < rows:
        account = ((yy >= y + h + .15 * h) & (yy <= y + 3.55 * h)
                   & (xx >= x - 4.9 * w) & (xx < x + w + 2 * pad) & (mask[area] > 0))
        if w > 80*s and account.any():
            # 这一版中文账号前缀和数字之间有空格，网络只命中后半行。
            line = ((yy >= y + 1.31*h) & (yy <= y + 2.08*h)
                    & (xx >= x - 2.65*w) & (xx <= x + 1.10*w))
            account |= line
            # 局部响应小于一个像素时，放大后的掩膜边缘仍会留下彩色点。
            account = cv2.dilate(account.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
            account &= ~stamp
        if np.count_nonzero(account.any(axis=1)) > 32*s and w < 75*s:
            # 重叠署名遮住账号下半部时，掩膜会在交界处留下一排半截字符。
            account = cv2.morphologyEx(account.astype(np.uint8), cv2.MORPH_CLOSE,
                                       np.ones((pad*2+1, pad*2+1), np.uint8)).astype(bool)
            account = cv2.dilate(account.astype(np.uint8), np.ones((max(3, pad),)*2, np.uint8)).astype(bool)
            account &= ~stamp
        patch[account] = prediction[account]
        missed = account & (mask[area] == 0)
        if missed.any():
            patch[missed] = _blend(source, account, max(1, h//2))[missed]
        if account.any():
            # 账号与另一层署名重叠时，网络会留下孤立的白色弧线。
            if np.count_nonzero(account.any(axis=1)) > 1.55 * h:
                median = cv2.medianBlur(patch, 5)
                arc = (patch - median).min(axis=2) > .08
                patch[account & arc] = median[account & arc]
            # 预测结果常留下账号形状的颗粒。按底图纹理强度抑制颗粒，避开物体边界。
            around = cv2.dilate(account.astype(np.uint8), np.ones((pad + 2,) * 2, np.uint8)).astype(bool)
            border = source[around & ~account & ~stamp]
            if len(border) and np.ptp(border, axis=0).max() < .065:
                # 限制采样半径，避免附近深色线条的颜色渗入账号区域。
                patch[account] = _blend(patch, account, pad)[account]
            else:
                smooth = cv2.bilateralFilter(patch, 0, .055, max(1., h * .13))
                patch[account] = smooth[account]
    # 角标压到物体边界时保留网络重建的轮廓。背景平滑时才用插值消除暗框。
    ring = cv2.dilate(stamp.astype(np.uint8), np.ones((2 * pad + 1,) * 2, np.uint8)).astype(bool) & ~stamp
    spread = np.ptp(np.percentile(patch[ring], [5, 95], axis=0), axis=0).max()
    if name == "doubao":
        # 密集网格穿过整行字时，插值和网络都会把纹理磨成一条平带。
        above = source[max(0, y - 2*h):y - pad, x:x + w]
        if len(above) > 2 and _high(cv2.cvtColor(above, cv2.COLOR_RGB2GRAY)).std() > .04:
            return original
    if spread > .19 and np.mean(mask[area][stamp] > 0) > .7:
        # 网络在彩色背景上会留下暗色字影。保留大轮廓，抑制字形尺度的色斑。
        proposal = patch.copy()
        proposal[stamp] = prediction[stamp]
        smooth = cv2.bilateralFilter(proposal, 0, .15, max(1., h * .22))
        patch[stamp] = smooth[stamp]
    else:
        filled = _blend(patch, stamp, max(1, h // 2))
        patch[stamp] = filled[stamp]
    _texture(source, patch, stamp, s)
    if account is not None:
        _texture(source, patch, account, s, stamp)
    if name == "rednote":
        finish(source, patch, stamp, account, s)
    # 重复转载时，主账号下方还可能有更小的角标。
    if name == "rednote" and w > 40 * s and bottom > 45 * s:
        second = badge(result, mask)
        if second and second[0] == "rednote" and second[3] < 38 * s:
            result = repair_badge(result, clean, mask, second)
    return result
