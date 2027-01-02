"""按小蛙头像和细线笔画定位斜排、横排署名。对缺少头像的小字逐段核对字形。"""

from functools import lru_cache


@lru_cache(maxsize=6)
def _strokes(rounded, horizontal=False, tilt=7):
    """两种细线排版。以四倍分辨率描出首尾、字距和装饰线，避免旋转时丢失笔画。"""
    import cv2  # type: ignore[import-not-found]
    import numpy as np

    if rounded:
        lines = [
            [(28, 118), (55, 113), (46, 96), (47, 62), (55, 49), (87, 55), (108, 39),
             (127, 45), (130, 61), (144, 73), (135, 100), (148, 111), (92, 104), (68, 114)],
            [(188, 59), (170, 54), (158, 69), (158, 90), (169, 99), (191, 92)],
            [(205, 50), (199, 96), (205, 72), (218, 72), (218, 93)],
            [(236, 66), (249, 67), (249, 90), (232, 90), (249, 79)],
            [(265, 61), (271, 87), (273, 69), (286, 64)],
            [(301, 75), (314, 75), (312, 63), (302, 65), (300, 86), (312, 90)],
            [(327, 63), (332, 84), (345, 81), (348, 62), (343, 96), (328, 102)],
            [(385, 53), (382, 94), (401, 68), (411, 95), (425, 55)],
            [(454, 78), (439, 72), (437, 94), (454, 91), (459, 98)],
            [(160, 120), (240, 109), (273, 108), (352, 118), (408, 120), (475, 103)],
            [(480, 32), (480, 61)], [(465, 45), (493, 48)], [(493, 80), (501, 71)],
            [(494, 97), (507, 94)], [(27, 50), (13, 39)], [(40, 41), (31, 24)],
        ]
        center, angle, logo = (258, 80), tilt if horizontal else 76, (90, 80)
    else:
        lines = [
            [(121, 39), (101, 30), (72, 38), (56, 65), (56, 94), (73, 114), (107, 118), (170, 104)],
            [(143, 30), (135, 97), (144, 64), (164, 56), (170, 90)],
            [(190, 59), (211, 56), (214, 100)],
            [(230, 54), (240, 100), (239, 69), (260, 55), (271, 101)],
            [(280, 84), (307, 71), (296, 57), (282, 67), (281, 86), (296, 100), (307, 97)],
            [(317, 54), (334, 98)], [(363, 31), (386, 107)], [(405, 34), (428, 100)],
            [(449, 60), (469, 57), (483, 103)], [(445, 98), (448, 86), (476, 74)],
            [(506, 118), (496, 89), (503, 78), (510, 53), (523, 45), (539, 52), (552, 63),
             (570, 56), (583, 63), (593, 83), (595, 100), (581, 109), (551, 119)],
        ]
        center, angle, logo = (326, 80), -72, (550, 80)
    mask = np.zeros((160, 640), np.float32)
    # 小字号衬线体经压缩和插值后，细线的亮度会散到两侧。
    serif = horizontal and not rounded
    thickness = 8 if serif else 7 if rounded else 4
    cv2.polylines(mask, [np.array(line, np.int32) for line in lines], False, 1, thickness)
    if serif:
        angle = 0
    matrix = cv2.getRotationMatrix2D(center, -angle, .25)
    width, height = (152, 68) if horizontal else (68, 152)
    matrix[:, 2] += (width // 2 - center[0], height // 2 - center[1])
    mask = cv2.warpAffine(cv2.GaussianBlur(mask, (0, 0), 4 if serif else 2.5), matrix, (width, height))
    strokes = mask - cv2.GaussianBlur(mask, (0, 0), 1.5)
    x, y, w, h = cv2.boundingRect((abs(strokes) > .03).astype(np.uint8))
    offset = matrix @ (*logo, 1) - (x, y)
    return strokes[y:y + h, x:x + w], offset, angle


def _fine(original):
    import cv2
    import numpy as np

    # 细线经过压缩常不再闭合。按短边还原到排版尺寸，放大预览也用同样的笔画复检。
    side = min(original.shape[:2]) // 4
    if side < 64:
        return
    height, width = original.shape[:2]
    # 斜排在右下角，接近横排的同款署名常在左侧配字上方。
    for rounded, tilt, size in ((True, None, 180), (False, None, 313), (True, 7, 164), (True, 1, 166)):
        horizontal = tilt is not None
        rows = 3 if horizontal else 1
        left, top = (0 if horizontal else width - side), height - rows * side
        gray = cv2.cvtColor(original[top:, left:left + side], cv2.COLOR_RGB2GRAY)
        method = cv2.INTER_CUBIC if side < size else cv2.INTER_AREA
        view = cv2.resize(gray, (size, rows * size), interpolation=method) * 255
        detail = np.clip(view - cv2.GaussianBlur(view, (0, 0), 1.5), -8, 8)
        template, offset, angle = _strokes(rounded, horizontal, tilt)
        scores = cv2.matchTemplate(detail, template, cv2.TM_CCORR_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < (.26 if side < 128 else .33):
            continue
        h, w = template.shape
        patch = detail[y:y + h, x:x + w]
        if patch.std() < .6:
            continue
        # 很小的图允许整体响应偏低，要求前后半段都有对应笔画。
        axis = 1 if horizontal else 0
        if score < .33 and any(
            cv2.matchTemplate(a, b, cv2.TM_CCORR_NORMED)[0, 0] < .20
            for a, b in zip(np.array_split(patch, 2, axis), np.array_split(template, 2, axis))
        ):
            continue
        scale = side / size
        center = (left, top) + (offset + (x, y)) * scale
        yield tuple(center), angle, 23 * scale, (template, offset)
        return


def _margin(original):
    """正方形配图的右侧或下沿，细字常与窄边框平行。先转正再比较，免受两侧边线干扰。"""
    import cv2
    import numpy as np

    height, width = original.shape[:2]
    side = min(height, width)
    if side < 256 or side < .9 * max(height, width):
        return
    gray = cv2.cvtColor(original, cv2.COLOR_RGB2GRAY)
    for angle, size, dx, dy, w, h in (
        (74, 664, .12, .12, 250, 250),
        (0, 880, .12, .12, 250, 250),
        (-9, 710, .88, .40, 232, 140),
        (-10, 1640, .24, .10, 520, 180),
        (-49, 1220, .055, .36, 490, 490),
        (-44, 1170, .055, .36, 490, 490),
    ):
        center = width - dx * side, height - dy * side
        matrix = cv2.getRotationMatrix2D(center, angle, size / side)
        matrix[:, 2] += (w // 2 - center[0], h // 2 - center[1])
        view = cv2.warpAffine(gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE) * 255
        detail = np.clip(view - cv2.GaussianBlur(view, (0, 0), 1.5), -5, 5)
        rounded = angle > 0
        template, offset, _ = _strokes(rounded, True, 0)
        if not rounded:
            start = round(offset[1]) - 11
            template = template[start:start + 22]
            offset = offset - (0, start)
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(detail, template, cv2.TM_CCORR_NORMED))
        if score < (.4 if rounded else .32):
            continue
        patch = detail[y:y + template.shape[0], x:x + template.shape[1]]
        # 小头像或星号可能被裁掉，仍须同时认出首字母和后续连笔。
        if patch.std() < .6 or any(
            cv2.matchTemplate(a, b, cv2.TM_CCORR_NORMED)[0, 0] < .24
            for a, b in zip(np.array_split(patch, 3, 1)[:2], np.array_split(template, 3, 1)[:2])
        ):
            continue
        logo = cv2.invertAffineTransform(matrix) @ (*(offset + (x, y)), 1)
        yield tuple(logo), angle, 23 * side / size, (template, offset)
        return


def _logo():
    import cv2
    import numpy as np

    glyph = np.zeros((26, 34), np.float32)
    outline = [(3, 15), (5, 10), (5, 7), (8, 4), (11, 3), (15, 7), (19, 7), (23, 3),
               (26, 4), (29, 7), (29, 10), (31, 15), (29, 19), (24, 22), (17, 23),
               (10, 22), (5, 19)]
    cv2.polylines(glyph, [np.array(outline, np.int32)], True, 1)
    for x in (10, 24):
        cv2.circle(glyph, (x, 10), 1, 1, -1)
    cv2.line(glyph, (15, 14), (19, 14), 1)
    glyph = cv2.GaussianBlur(glyph, (0, 0), .85)
    return glyph - cv2.GaussianBlur(glyph, (0, 0), 1.8)


def _locations(original):
    import cv2
    import numpy as np

    fine = next(_fine(original), None) or next(_margin(original), None)
    if fine:
        yield fine
    height, width = original.shape[:2]
    scale = min(1., 1280 / max(height, width))
    h, w = height // 5, width // 5
    if min(h, w) * scale < 12:
        return
    logo = _logo()
    for y in (0, height - h):
        for x in (0, width - w):
            tile = original[y:y + h, x:x + w] * 255
            if scale < 1:
                tile = cv2.resize(tile, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(tile, cv2.COLOR_RGB2GRAY)
            diff = gray - cv2.GaussianBlur(gray, (0, 0), 1.5)
            # 浅色细线围成的空腔给出图标中心、方向和尺寸，避免逐角度扫整幅图。
            _, labels, stats, _ = cv2.connectedComponentsWithStats((diff <= 1).astype(np.uint8), connectivity=4)
            left, top, ww, hh, area = stats.T
            possible = ((area > 80) & (area < 2000) & (ww > 8) & (ww < 59) & (hh > 8) & (hh < 59)
                        & (area > .46 * ww * hh) & (left > 0) & (top > 0)
                        & (left + ww < gray.shape[1]) & (top + hh < gray.shape[0]))
            for i in np.flatnonzero(possible):
                box_left, t, a, b, _ = stats[i]
                points = cv2.findNonZero((labels[t:t + b, box_left:box_left + a] == i).astype(np.uint8))
                (cx, cy), (major, minor), angle = cv2.minAreaRect(points)
                if major < minor:
                    major, minor, angle = minor, major, angle - 90
                if not 1.2 * minor < major < 1.65 * minor:
                    continue
                cx, cy = cx + int(box_left), cy + int(t)
                for rotation in (angle, angle + 180):
                    matrix = cv2.getRotationMatrix2D((cx, cy), rotation, 25 / major)
                    matrix[:, 2] += (17 - cx, 13 - cy)
                    patch = cv2.warpAffine(diff, matrix, (34, 26))
                    if cv2.matchTemplate(patch, logo, cv2.TM_CCORR_NORMED)[0, 0] > .48:
                        yield (x + cx / scale, y + cy / scale), rotation, major / scale, None
                        break


def signature(original) -> bool:
    return next(_locations(original), None) is not None


def _blend(clean, matrix, repaired, mask):
    import cv2
    import numpy as np

    patch = np.dstack((repaired * mask[..., None], mask))
    layer = cv2.warpAffine(patch, matrix, clean.shape[1::-1], flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    return clean * (1 - layer[..., 3:]) + layer[..., :3]


def _edge(clean, matrix):
    """角标跨过平滑轮廓时，从两侧未遮挡的弧线插值，沿弧线分别延续前后景。"""
    import cv2
    import numpy as np

    strip = cv2.warpAffine(clean, matrix, (640, 220), borderMode=cv2.BORDER_REPLICATE)
    background = np.median(strip[15:30], axis=0)
    foreground = np.median(strip[182:193], axis=0)
    delta = foreground - background
    contrast = np.sum(delta ** 2, axis=1)
    if np.min(contrast[300:590]) < .09:
        return clean
    weight = np.sum((strip - background) * delta, axis=2) / np.maximum(.001, contrast)
    boundary = np.argmax(weight[75:190] > .55, axis=0) + 75
    x = np.arange(640)
    anchors = ((x > 310) & (x < 600) & (boundary > 80) & (boundary < 175))
    for tolerance in (9, 4, 2):
        if anchors.sum() < 115 or not anchors[540:].any() or not anchors[:380].any():
            return clean
        line = np.polyval(np.polyfit(x[anchors], boundary[anchors], 3), x)
        anchors &= abs(line - boundary) < tolerance
    if anchors.sum() < 135 or np.ptp(line[380:540]) > 60:
        return clean
    # 只在角标附近沿弧线两侧取色，避免把远处身体的明暗变化带进来。
    y = np.arange(220)[:, None]
    distance = np.asarray(y - line, dtype=np.float32)
    color = strip[np.clip(np.int32(line + 13), 0, 219), x]
    color = cv2.GaussianBlur(color[None], (41, 1), 9)
    mix = np.clip((distance + 2) / 3, 0, 1)[..., None]
    repaired = background + (color - background) * mix
    extent = np.minimum((distance + 49) / 12, (18 - distance) / 8)
    mask = np.clip(extent, 0, 1) * np.clip((95 - abs(x - 463)) / 22, 0, 1).astype(np.float32)
    return _blend(clean, matrix, repaired, mask)


def repair_signature(model, original, clean):
    import cv2
    import numpy as np

    for center, angle, size, match in _locations(original):
        matrix = cv2.getRotationMatrix2D(center, angle, 49 / size)
        matrix[:, 2] += (320 - center[0], 64 - center[1])
        strip = cv2.warpAffine(clean, matrix, (640, 128), borderMode=cv2.BORDER_REPLICATE)
        if match is not None and angle <= 0 and match[0].shape[1] > match[0].shape[0]:
            # 细衬线末端的小图案常被剪掉。只沿字行消掉低反差笔画，保护与其平行的边线。
            blurred = cv2.GaussianBlur(strip, (91, 1), 18)
            delta = np.max(np.abs(blurred - strip), axis=2)
            rows, cols = np.indices(delta.shape, dtype=np.float32)
            edge = np.minimum.reduce((rows - 31, 98 - rows, cols - 30, 356 - cols))
            mask = np.clip(edge / 9, 0, 1) * np.clip((.105 - delta) / .04, 0, 1)
            if np.max(strip[18:27, 46:350]) < .38 and strip[100:114, 60:340].mean() > .22:
                # 深色玻璃与平行亮边之间的署名。分别取亮边上方和字行上方的暗色，保留竖向反射。
                upper = cv2.GaussianBlur(strip[19:29].mean(0)[None], (21, 1), 5)
                lower = cv2.GaussianBlur(strip[91:95].mean(0)[None], (41, 1), 8)
                t = np.clip((rows-25)/68, 0, 1)[..., None]
                blurred = (1-t)*upper + t*lower
                mask = np.clip(np.minimum.reduce([rows-25, 96-rows, cols-29, 365-cols])/10, 0, 1)
            elif angle == 0 and np.ptp(strip[89:99, 50:342], axis=(0, 1)).max() < .12:
                # 底部纯色留白，避免把署名的亮度带进整行，保护高反差的字幕。
                paper = np.median(strip[89:99, 50:342], axis=(0, 1))
                mask = np.clip(np.minimum.reduce([rows-28, 103-rows, cols-28, 368-cols])/10, 0, 1)
                keep = np.clip((.15-abs(strip-paper).max(2))/.07, 0, 1)
                mask *= cv2.GaussianBlur(keep, (0, 0), 2.8) * np.minimum(1., keep*2)
                blurred = np.broadcast_to(paper, strip.shape)
            clean = _blend(clean, matrix, blurred, mask)
            continue
        _, logits = model.look(strip)
        marked = (logits > 0).astype(np.uint8)
        marked[:24] = marked[104:] = 0
        # 署名有两种排版。只处理一侧的字，保留另一侧和附近的画面轮廓。
        left, right = marked[:, :290].sum(), marked[:, 350:].sum()
        if marked[:, 290:350].sum() < 1000 or max(left, right) < 1000 or min(left, right) > 500:
            continue
        if left > right:
            marked[:, 350:] = 0
        else:
            marked[:, :290] = 0
        # 单靠亮度会误擦附近的白线。只有整串字形匹配时才补回漏掉的装饰笔画。
        horizontal = False
        if match is not None:
            template, offset = match
            landscape = template.shape[1] > template.shape[0]
            horizontal = landscape and angle < 45
            align = cv2.getRotationMatrix2D(tuple(offset), 0 if landscape and not horizontal else angle, 49 / 23)
            align[:, 2] += (320, 64) - offset
            marked[cv2.warpAffine(template, align, (640, 128)) > .03] = 1
        distance = cv2.distanceTransform(1 - marked, cv2.DIST_L2, 3)
        support = np.clip(((16 if left > right else 11) - distance) / 5, 0, 1)
        if horizontal:
            # 横排常紧挨上下两道边框，只在字身和下划线内侧羽化。
            rows = np.arange(len(strip))[:, None]
            support *= np.clip(np.minimum(rows - 32, 98 - rows) / 8, 0, 1)
        # 网络容易漏掉首字母、下划线及小星星。开运算估计浅色笔画下的渐变，
        # 仅取比背景亮的部分，避免把整条署名下方的主体边缘一并抹平。
        x, end = (26, 360) if left > right else (268, 554)
        top = strip[16:30, x + 14:end - 24]
        texture = top - cv2.GaussianBlur(top, (0, 0), 2)
        if np.std(texture) > .015 or np.ptp(top, axis=(0, 1)).max() > .22:
            continue
        # 若仍有白底标牌从下方伸进文字，不能沿着署名将它截断。
        overlap = False
        if right > left and original is not clean and np.ptp(top, axis=(0, 1)).max() < .08:
            before = cv2.warpAffine(original, matrix, (640, 128), borderMode=cv2.BORDER_REPLICATE)
            changed = np.abs(before - strip).max(axis=2) > .03
            overlap = np.count_nonzero(changed[36:105, 360:548]) > 120
        if right > left and not overlap and np.count_nonzero(strip[98:105, 400:550].min(axis=2) > .8) > 12:
            continue
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (33, 33))
        repaired = cv2.GaussianBlur(cv2.morphologyEx(strip, cv2.MORPH_OPEN, kernel), (0, 0), 2.5)
        gain = cv2.cvtColor(strip - repaired, cv2.COLOR_RGB2GRAY)
        mask = np.clip((gain * 255 - 1) / 2, 0, 1) * support
        if overlap or (match is not None and not horizontal and angle > 0 and size < 18
                       and np.ptp(top, axis=(0, 1)).max() < .08):
            # 角标截断单词，开运算会把角标的阴影留在笔画中。只在平坦底色上
            # 补齐已擦掉的交叠部分，避开与底色相差很大的角色轮廓。
            color = np.median(strip[16:30], axis=0)
            color = cv2.GaussianBlur(color[None], (31, 1), 6)
            diff = strip - color
            safe = (diff.min(axis=2) > -.12) & (diff.max(axis=2) < .46)
            if overlap:
                support[40:101, 365:534] = 1
            repaired = np.broadcast_to(color, strip.shape)
            mask = support * safe
        elif horizontal and abs(angle) < 3:
            # 接近水平的署名常落在配字上方的渐变里，用上下两条窄带延续明暗。
            above = np.median(strip[23:30], axis=0)
            below = np.median(strip[94:99], axis=0)
            if np.ptp(below[280:540], axis=0).max() < .20:
                weight = np.clip((np.arange(len(strip), dtype=np.float32) - 26) / 70, 0, 1)
                repaired = above + (below - above) * weight[:, None, None]
                mask = support
        # 头像与基线可能相差几度，离头像最远的首字母弧线会向下伸出。
        bottom = max(100, int(np.nonzero(marked)[0].max()) + 13)
        mask[:24] = mask[bottom:] = 0
        mask[:, :x] = mask[:, end:] = 0
        clean = _blend(clean, matrix, repaired, mask)
        if overlap:
            clean = _edge(clean, matrix)
    return clean
