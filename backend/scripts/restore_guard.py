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


def _stacked(delta):
    # 两层白字，第一行比第二行短，两侧不能有笔画。
    density = cv2.resize((delta > 40 / 255).astype(np.float32), (6, 2), interpolation=cv2.INTER_AREA)
    return (density[0, [0, -1]].max() < .05 and density[0, 2:4].min() > .2
            and density[1].min() > .08 and density[1].max() < .72)


def _sloped_background(patch):
    # 用上下两行的明暗交界推回被账号遮住的斜边。两边必须平滑，且与未遮挡区域吻合。
    h, w = patch.shape[:2]
    edges = patch[[0, -1]]
    steps = np.diff(edges.mean(2), axis=1)
    if np.std(steps) > .012 or np.min(np.abs([steps.min(1), steps.max(1)])) < .018:
        return None
    left, right = steps.argmax(1), steps.argmin(1)
    if (max(left) > .3*w or min(right) < .7*w or min(left) < 2 or max(right) > w-4
            or np.abs(np.diff([left, right])).max() > h):
        return None
    knots = np.column_stack((np.zeros(2), left + .5, right + .5, np.full(2, w - 1)))
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    lines = (1-t)*knots[0] + t*knots[1]
    x = np.arange(w)

    def warp(row):
        coords = np.array([np.interp(x, line, knots[row]) for line in lines], np.float32)
        return cv2.remap(edges[row:row+1], coords, np.zeros_like(coords), cv2.INTER_LINEAR)

    fill = (1-t[..., None])*warp(0) + t[..., None]*warp(1)
    if np.mean(np.abs(fill-patch).max(2) < .045) < .55:
        return None
    # 留白处渐变衔接，避免在账号左右两端留下接缝。
    width = max(1, h // 10)
    weight = np.clip(np.minimum(x, w-1-x) / width, 0, 1).astype(np.float32)
    return patch + weight[None, :, None] * (fill-patch)


def _note(delta, *, gap=False):
    # 底部居中的抖音号。音符右侧是一排分开的白字，不擦普通字幕。
    h, w = delta.shape
    ink = (delta > 65 / 255).astype(np.uint8)
    _, _, boxes, _ = cv2.connectedComponentsWithStats(ink)
    letters = [(x, y, a, b) for x, y, a, b, _ in boxes[1:] if b > .4*h]
    density = cv2.resize(ink.astype(np.float32), (8, 1), interpolation=cv2.INTER_AREA)[0]
    if gap:
        # 账号前的冒号和空格可能单占一格，仍需看到完整的数字串。
        if len(letters) < 12 or density[3] > .04:
            return False
        density = np.delete(density, 3)
    if len(letters) < 8 or not np.all((density > .04) & (density < .55)):
        return False
    x, y, a, b = min(letters)
    if x > h/3 or not .6 < a/b < 1.1:
        return False
    logo = cv2.resize(ink[y:y+b, x:x+a].astype(np.float32), (3, 3), interpolation=cv2.INTER_AREA)
    return (logo[0, 0] < .12 and logo[0, 1] > .3 and logo[0, 2] > .15
            and logo[2, 0] > .3 and logo[2, 2] < .25)


def _handle(original, mask):
    # 黑色留边中的白色账号。要求整条底边没有其他内容，且首字为带内圈的 @。
    rows, cols = mask.shape
    if rows < cols or cols < 320:
        return None
    depth = round(.06 * cols)
    support = mask[-depth:] > .5
    if not support.any():
        return None
    strip = original[-depth:]
    x, y, w, h = cv2.boundingRect((strip.max(2) > 0).astype(np.uint8))
    if (x < .6 * cols or y < 2 or cols-x-w < 2 or depth-y-h < 2 or h < 14
            or not 3 < w/h < 10 or support[y:y+h, x:x+w].mean() < .3
            or np.ptp(strip, axis=2).max() > .01):
        return None
    text = (strip[y:y+h, x:x+w, 0] > .5).astype(np.uint8)
    boxes = cv2.connectedComponentsWithStats(text)[2][1:]
    if not len(boxes):
        return None
    left, top, width, height, _ = boxes[boxes[:, 0].argmin()]
    if left > 1 or not .8 < width/height < 1.2 or height < .7*h:
        return None
    letter = text[top:top+height, left:left+width]
    # 首字符上半部从外到内至少四笔，下半部的外圈在右侧开口。
    strokes = np.sum(np.diff(np.pad(letter.astype(np.int8), ((0, 0), (1, 1))), axis=1) > 0, axis=1)
    if (np.median(strokes[height//3:height*2//3]) < 4 or letter[-height//5:, -width//4:].any()
            or not letter[-height//6:, width//3:width*2//3].any()):
        return None
    return np.s_[rows-depth+y:rows-depth+y+h, x:x+w], np.zeros((h, w, 3), np.float32)


def secondary_label(original, mask, prediction):
    # 二次转载的左下斜排小字。只在右下已有平台字形时检查，同时要求掩膜呈细长斜线。
    h, w = mask.shape
    x, offset, a, b = cv2.boundingRect((mask[3*h//4:, :w//4] > 0).astype(np.uint8))
    if not .08*w <= a <= .21*w or not .25*a < b < .85*a:
        return None
    y = 3*h//4 + offset
    box = np.s_[y:y+b, x:x+a]
    region = mask[box] > 0
    v, u = np.where(region)
    if (not .2 < region.mean() < .65 or np.corrcoef(u, v)[0, 1] > -.76
            or np.ptp(original[box], axis=(0, 1)).max() > .35):
        return None
    delta = (original[box] - prediction[box]).mean(2)[region]
    if np.mean(delta > .02) < .12 or np.mean(delta < -.02) > .1:
        return None
    area = np.s_[max(0, y-b):y+2*b, max(0, x-b):x+a+b]
    ink = np.zeros(mask[area].shape, np.uint8)
    i, j = min(b, y), min(b, x)
    ink[i:i+b, j:j+a] = region
    filled = cv2.inpaint(np.rint(original[area]*255).astype(np.uint8), ink, 3, cv2.INPAINT_NS)
    patch = np.where(ink[..., None] > 0, filled / 255, original[area])
    return area, patch


def _edge_icon(original, mask, prediction):
    rows, cols = mask.shape
    side = min(rows, cols)
    strip = mask[-round(.13*side):, -round(.36*side):]
    x, y, w, h = cv2.boundingRect((strip > 0).astype(np.uint8))
    if h < 8 or w < .1 * side:
        return None
    x += cols - strip.shape[1]
    y += rows - strip.shape[0]
    # 青色方图标和两行 GIF 字样。网络只圈出右侧文字，用左侧图标的配色核实。
    if (2 < w/h < 3 and .09*side < h < .12*side and cols-x-w < .1*h
            and rows-y-h < .12*h and x > h):
        icon = original[y:y+h, x-h:x]
        if (np.mean(icon[..., 2] - icon[..., 0] > .28) > .32
                and np.mean(icon[..., 0] - icon[..., 2] > .25) > .04):
            teal = icon[..., 2] - icon[..., 0] > .28
            start = int(np.argmax(teal.sum(0) > h*.35))
            if not (teal.sum(0) > h*.35).any():
                return None
            box = np.s_[y-3:, x-h+max(0, start-2):]
            source = original[box]
            if source[:3].min() > .8:
                # 浅色底图沿用上方底色，保留伸入图标左下方的深色轮廓。
                background = np.median(source[:3], axis=(0, 1))
                patch = np.broadcast_to(background, source.shape).copy()
                keep = (source[..., 1] < .64) & (source[..., 2] - source[..., 0] < .28)
                patch[:, 0] = np.where(keep[:, :1], source[:, 0], background)
                return box, patch
    # 画面下缘截断的白字。上方是渐变时延伸斜率，遇到线条或纹理则不动。
    if (rows == y+h and .12*side < w < .18*side and 4 < w/h < 6
            and .01*side < cols-x-w < .05*side and np.mean(mask[y:, x:x+w] > 0) > .78):
        box = np.s_[y-2:, x-2:x+w+2]
        top = original[y-h:y-2, x-2:x+w+2]
        ink = original[y:, x:x+w].min(2) > .68
        if (.13 < ink.mean() < .6 and np.ptp(top, axis=(0, 1)).max() < .24
                and np.max(np.abs(np.diff(top, axis=1))) < .1 and top.mean() < .6):
            step = np.clip((top[-2:].mean(0)-top[:2].mean(0))/(len(top)-2), -.009, .009)
            value = top[-2:].mean(0) + np.arange(1, h+3)[:, None, None]*step
            return box, np.clip(value, 0, 1)
    # 浅色胶囊与紧邻的长账号同时出现，分别擦除，保留两行之间的细缝。
    if .2*side < w < .31*side and .07*side < h < .12*side:
        region = mask[y:y+h, x:x+w] > 0
        boxes = cv2.connectedComponentsWithStats(region.astype(np.uint8))[2][1:]
        if len(boxes) == 2:
            (left, t, a, b, n), (u, v, c, d, count) = boxes
            if (1.7 < a/b < 2.35 and left > .55*w and t+b < v and c > .85*w and c/d > 5
                    and n > .72*a*b and count > .6*c*d and cols-x-w < .04*side
                    and original[y:y+b, x+left:x+left+a].min() > .9):
                box = np.s_[y:y+h, x:x+w]
                patch = prediction[box].copy()
                patch[:b, left:left+a] = np.median(original[y-3:y, x+left:x+left+a], axis=0)
                return box, np.where(region[..., None], patch, original[box])
    return None


def edge_label(original, mask, prediction=None):
    """定位浅底角标、上下两行生成标记和带音符的底部账号。"""
    rows, cols = mask.shape
    side = min(rows, cols)
    if side < 180:
        return None
    for upper in (True, False):
        span = round(.1 * side)
        start = 0 if upper else rows - span
        end = cols // 4 if upper else cols
        area = mask[start:start + span, :end]
        x, offset, w, h = cv2.boundingRect((area > 0).astype(np.uint8))
        y = start + offset
        if h < 9 or min(x, y, rows-y-h, cols-x-w) < 2:
            continue
        if np.mean(area[offset:offset+h, x:x+w] > .5) < .48:
            continue
        left = upper and x < .03*side and 2 < w/h < 2.9 and .10 < w/side < .18
        right = not upper and cols-x-w < .04*side and rows-y-h < .04*side
        stack = right and 1.3 < w/h < 1.95 and .06 < w/side < .12
        pale = right and 4.2 < w/h < 6 and .13 < w/side < .21
        note = (not upper and 6 < w/h < 11 and .3 < w/side < .55
                and abs(x + w/2 - cols/2) < .03*cols and rows-y-h < .05*side)
        if not (left or stack or pale or note):
            continue
        pad = min(max(2, round(.13*h)), x-1, cols-x-w-1, rows-y-h-1, y-1)
        box = np.s_[y-pad-1:y+h+pad+1, x-pad-1:x+w+pad+1]
        patch = original[box]
        t = np.linspace(0, 1, len(patch), dtype=np.float32)[:, None, None]
        background = (1-t)*patch[0] + t*patch[-1]
        core = np.s_[pad+1:-pad-1, pad+1:-pad-1]
        delta = (patch[core] - background[core]).mean(2)
        if note:
            if not _note(delta):
                if _note(delta, gap=True):
                    slope = _sloped_background(patch)
                    if slope is not None:
                        return box, slope
                continue
            # 只补白色笔画，保留脚边等从侧面进入的轮廓。
            ink = np.zeros(patch.shape[:2], np.uint8)
            ink[core] = delta > .12
            # 较大的白字在暗背景上会带一圈投影，需一并清除。
            radius = max(1, h//10) if max(patch[0].mean(), patch[-1].mean()) < .15 else 1
            kernel = np.ones((3, 3), np.uint8) if radius == 1 else cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (2*radius+1,)*2)
            ink = cv2.dilate(ink, kernel)
            filled = cv2.inpaint(np.rint(patch * 255).astype(np.uint8), ink, 3, cv2.INPAINT_NS)
            restored = np.where(ink[..., None] > 0, filled / 255, patch)
            # 大号字下的暗纹理用相邻区域的细节补回，均匀底色和轮廓附近不借纹理。
            start = box[0].start
            if radius >= 4 and start >= len(patch):
                sample = original[start-len(patch):start, box[1]]
                detail = sample - cv2.GaussianBlur(sample, (0, 0), 2)
                if sample.mean() < .16 and .002 < detail.std() < .04:
                    smooth = cv2.GaussianBlur(restored, (0, 0), radius*.75)
                    coverage = cv2.GaussianBlur(ink.astype(np.float32), (0, 0), radius)
                    weight = np.minimum(1., 2*coverage)[..., None]
                    restored += weight * (smooth + np.clip(detail, -.045, .045) - restored)
                    restored = np.clip(restored, 0, 1)
            # 暗草地、衣纹等背景的上下两端亮度接近，但不能把颗粒拉成竖线。
            if (patch[0].mean() < .32 or patch[-1].mean() < .32
                    or np.std(np.diff(patch[0], axis=0)) > .018):
                return box, restored
            # 数字间常残留压缩形成的暗点。平滑处沿列插值，靠近轮廓仍逐笔修。
            ends = np.abs(patch[0] - patch[-1]).max(1)
            weight = np.clip((.16 - ends) / .06, 0, 1)
            weight[:pad+1] = weight[-pad-1:] = 0
            return box, restored + weight[None, :, None] * (background - restored)
        edge = np.concatenate((patch[0], patch[-1], patch[:, 0], patch[:, -1]))
        if stack:
            if np.ptp(edge, axis=0).max() > .25 or not _stacked(delta):
                continue
        else:
            # 接近白色的背景上只有字的阴影。要求内部有字迹，外沿平滑且近白。
            if (edge.min() < .86 or np.ptp(edge, axis=0).max() > .12
                    or not .009 < delta.std() < .05 or np.mean(delta < -.035) < .04):
                continue
        if max(np.abs(np.diff(edge_part, axis=0)).max()
               for edge_part in (patch[0], patch[-1], patch[:, 0], patch[:, -1])) > (.06 if stack else .025):
            continue
        # 仅在平滑处沿四边插值，保持原有的明暗渐变。
        u = np.linspace(0, 1, patch.shape[1], dtype=np.float32)[None, :, None]
        diff = patch[:, [0, -1]] - background[:, [0, -1]]
        background += (1-u)*diff[:, :1] + u*diff[:, 1:]
        return box, np.clip(background, 0, 1)
    if prediction is not None:
        icon = _edge_icon(original, mask, prediction)
        if icon is not None:
            return icon
    return _handle(original, mask)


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
