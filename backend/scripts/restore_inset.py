"""定位缩略图内框上的生成标记和社交平台角标。"""


def _edges(gray):
    import numpy as np

    # 在画面中段找贯穿的直边，限制每个像素的贡献以排除局部强轮廓。
    delta = np.abs(np.diff(gray[:, 70:190], axis=0))
    strength = np.minimum(delta, 10).mean(axis=1)

    def first(values):
        hits = np.flatnonzero(values > max(5, .8 * values.max()))
        return int(hits[0]) + 1 if hits.size else 0

    return first(strength[:95]), len(gray) - first(strength[::-1][:100])


def _mark(gray):
    import cv2  # type: ignore[import-not-found]
    import numpy as np

    def match(region, pattern, contrast=3, highpass=True):
        if highpass:
            region = region - cv2.GaussianBlur(region, (0, 0), 1.65)
        _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(region, pattern, cv2.TM_CCOEFF_NORMED))
        patch = region[v:v + len(pattern), u:u + pattern.shape[1]]
        return (score if patch.std() >= contrast else 0), u, v

    # 左下 K 形图标和同一行的浅色账号，有时没有外框。
    k = np.zeros((9, 9), np.float32)
    cv2.line(k, (2, 2), (2, 6), 1, 2)
    cv2.polylines(k, [np.array([(6, 1), (3, 4), (7, 7)], np.int32)], False, 1, 2)
    score, u, v = match(gray[-48:-19, 1:25], k, 18)
    if score > .56:
        x, y = u + 1, len(gray) - 48 + v
        account = gray[y:y + 9, x + 10:x + 29]
        # 一条贯穿竖线也有很高的方差，账号需要多处分离的明暗变化。
        if account.std() > 9 and np.count_nonzero(np.abs(np.diff(account.mean(axis=0))) > 6) >= 5:
            return x - 1, y - 1, x + 31, y + 10, "dots"

    left, right = _edges(gray.T)
    top, bottom = _edges(gray)
    w, h = right - left, bottom - top
    if (min(left, top, gray.shape[1] - right, len(gray) - bottom) < 4
            or min(w, h) < 116 or not 195 <= max(w, h) <= 212):
        return None
    # 方形内图下方与外框同色时，主体的脚可能比框线更显眼。
    border = np.abs(gray[bottom, 70:190] - gray[bottom - 1, 70:190])
    if (w > h + 7 and 190 < h < 198 and top + w < len(gray) - 4
            and np.minimum(border, 10).mean() < 8):
        bottom = top + w
    frame = gray[top:bottom, left:right]
    box = np.zeros((13, 25), np.float32)
    box[1:-1, 1:-1] = 1
    box[2:-2, 2:-2] = 0
    box[5:9, 4:21] = .8
    score, u, v = match(frame[:17, :32], box, 4)
    if score > .42 and u >= 2:
        return left + u, top + v, left + u + 25, top + v + 13

    # 白底上外框会消失，只剩几级灰度的字影。上下两侧都要比字行亮，
    # 且横向能辨出多处独立笔画，排除压缩色带和单调渐变。
    corner = frame[1:16, :27]
    if corner.min() > 226:
        letters = corner[5:11, 2:22].mean(0)
        below = corner[12:, 2:22]
        if (below.std() < 3 and corner[:3, 2:22].mean() - letters.mean() > 1.5
                and np.count_nonzero(below.mean(0) - letters > 3) >= 12
                and np.count_nonzero(abs(np.diff(letters)) > 1.3) >= 4):
            return left + 2, top + 2, left + 26, top + 13

    # 底部正中的音符图标必须和一整行账号同时出现。
    center = (left + right) // 2
    note = np.zeros((9, 12), np.float32)
    note[1:3, 5:8] = note[2:4, 7:10] = note[3:7, 5:7] = 1
    note[3, 2:4] = note[4:7, 1] = note[5, 0] = note[7, 2:6] = 1
    score, u, v = match(gray[bottom - 18:bottom - 2, center - 50:center - 28], note, 19)
    if score > .43:
        x, y = center - 50 + u, bottom - 18 + v
        letters = gray[y + 2:y + 7, x + 12:x + 87]
        if np.mean(letters - gray[y - 1:y, x + 12:x + 87]) > 32:
            return x - 2, y - 2, x + 93, y + 10, "account"

    # 账号只露出上半截，左段亮笔画和右段细字之间有一小片平坦的空白。
    rim = frame[-4:, -75:]
    if (rim[:, 15:30].mean() - frame[-9:-5, -60:-45].mean() > 22
            and np.count_nonzero(np.abs(np.diff(rim[:, -23:].mean(0))) > 6) >= 7
            and rim[:, 32:48].std() < 6 and frame[-9:-5, -23:].std() < 6):
        return right - 75, bottom - 5, right, bottom, "cut"

    # 灰底白字的圆角标签有时被内框截断。
    label = np.zeros((11, 22), np.float32)
    label[4:] = -1
    label[7:10, 4:-4] = -.35
    score, _, _ = match(frame[-14:, -26:-1], label, 9, False)
    if score > .56 and frame[-14:-12, -22:-2].mean() > 230:
        return right - 28, bottom - 13, right - 1, bottom - 1, "grid"

    star = np.zeros((11, 11), np.float32)
    for j in range(1, 10):
        half = round(4.2 / (abs(5 - j) + 1))
        star[j, 5 - half:6 + half] = 1
    score, u, v = match(frame[-18:-2, -21:-2], cv2.GaussianBlur(star, (5, 5), .8), 4)
    if score > .67 and frame[-18 + v:-7 + v, -21 + u:-10 + u].std() < 22:
        return right - 21 + u, bottom - 18 + v, right - 10 + u, bottom - 7 + v

    # 缩小到四五个像素高后仍能辨别的字距、横画及中间的 AI。
    line = np.zeros((9, 27), np.float32)
    line[2:-2] = .8
    line[2] = line[-3] = 1
    line[:, [4, 9, 14, 16, 21]] = 0
    line[2:5, 10] = line[2:5, 13] = 0
    line[5:7, 11:13] = 0
    score, u, v = match(frame[-16:-1, -37:-1], line)
    if score > .48 and 1 <= u <= 5:
        y = bottom - 16 + v
        return right - 35, y, right - 4, min(bottom - 1, y + 11), "line"

    # 右半部叠在白底上时，左边有三组亮笔画，右边只留下暗阴影。
    strokes = frame[-11:-5, -33:-18].mean(axis=0)
    shadow = frame[-14:-12, -12:-4].mean()
    if (shadow > 245 and shadow - frame[-11:-5, -12:-4].mean() > 5
            and strokes.mean() - frame[-13:-11, -33:-18].mean() > 7
            and min(strokes[:4].mean(), strokes[6:10].mean(), strokes[12:].mean())
            > max(strokes[4:6].mean(), strokes[10:12].mean()) + 5):
        return right - 35, bottom - 13, right - 4, bottom - 3

    small = np.zeros((8, 21), np.float32)
    small[2:-2] = 1
    small[:, [4, 9, 14, 18]] = 0
    score, u, v = match(frame[-13:-2, -28:-2], small, 8)
    if score > .35 and u >= 3:
        return right - 26, bottom - 13 + v, right - 1, bottom - 1, "line"

    glyph = np.zeros((10, 13), np.float32)
    glyph[2:-2, 2:-2] = 1
    glyph[3:-3, 3:-3] = 0
    glyph[5, 1:-1] = 1
    score, _, _ = match(frame[-14:-1, -39:-19], glyph)
    if score > .52:
        return right - 36, bottom - 13, right - 4, bottom - 3
    return None


def _bounds(original):
    import cv2

    h, w = original.shape[:2]
    if h < 180 or not .78 * h <= w <= 1.2 * h:
        return None
    # 同时检查缩略图和放大后的成品，所有测量都在缩略图坐标系内完成。
    scale = h / 261
    rgb = cv2.resize(original, (round(w / scale), 261), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY) * 255
    bounds = _mark(gray)
    if bounds:
        return tuple(round(a * scale) for a in bounds[:4]) + (bounds[4] if len(bounds) > 4 else "",)
    return None


def _clipped_label(original):
    """白底图片顶部只剩圆角框底边时，检查双重投影和两端的留白。"""
    import cv2
    import numpy as np

    scale = min(original.shape[:2]) / 900
    if scale < .7:
        return None
    patch = original[:round(29 * scale), :round(150 * scale)]
    if patch.min() < .90 or np.ptp(patch, axis=2).max() > .04:
        return None
    gray = cv2.resize(patch.mean(2), (150, 29), interpolation=cv2.INTER_AREA) * 255
    if min(gray[:, :10].min(), gray[:, -10:].min(), gray[-4:].min()) < 249:
        return None
    # 细白边夹在两道阴影中间，横贯标签的左右两半。
    halves = gray[:, 30:114].reshape(29, 2, -1).mean(2)
    for j in range(7, 17):
        if (halves[j].min() > 252 and (halves[j] - halves[j-2]).min() > 6
                and (halves[j] - halves[j+3]).min() > 9
                and gray[:j, 12:25].mean(0).min() < 252
                and gray[:j, 124:135].mean(0).min() < 252):
            return round(10 * scale), 0, round(139 * scale), round(24 * scale), "rim"
    return None


def _platform(original, mask):
    """只核对网络已经定位的角标，避开同图中的校徽、插画文字等。"""
    if mask is None:
        return
    import cv2
    import numpy as np

    h, w = mask.shape
    for x, y, width, height in ((0, 0, w // 3, h // 6), (w * 4 // 5, h * 4 // 5, w, h)):
        region = mask[y:y + height, x:x + width]
        if not region.size or not region.any():
            continue
        stats = cv2.connectedComponentsWithStats((region > 0).astype(np.uint8))[2]
        for u, v, a, b, count in stats[1:]:
            box_left, t = x + int(u), y + int(v)
            r, d = box_left + int(a), t + int(b)
            if b < 12 or count < a * b * .38:
                continue
            patch = original[t:d, box_left:r]
            gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
            if not x:
                # bilibili 末尾两个相同的字组。比较高频，忽略身后的色带。
                if (h > 500 or box_left > .04*w or t > .05*h or not .05 < b/h < .1
                        or not 1.8 <= a/b <= 5):
                    continue
                hp = gray - cv2.GaussianBlur(gray, (0, 0), 2)
                for period in range(round(.77*b), min(a//2, round(.97*b)) + 1):
                    right, left = hp[:, -period:], hp[:, -2*period:-period]
                    if (min(right.std(), left.std()) > .08
                            and cv2.matchTemplate(left, right, cv2.TM_CCOEFF_NORMED).item() > .42):
                        return box_left, t, r, d, "bili"
                continue
            if min(w, h) < 480 or min(w-r, h-d) < 3 or max(w-r, h-d) > 1.85*b:
                continue
            if .94 < a/b < 1.06 and .04 < b/min(w, h) < .08:
                # 四角星，中心横竖贯穿，四个角内凹。
                yy = np.abs(np.linspace(-1, 1, b))[:, None]
                xx = np.abs(np.linspace(-1, 1, a))[None, :]
                star = np.sqrt(xx) + np.sqrt(yy) < 1.30
                support = mask[t:d, box_left:r] > 0
                # 压在明暗交界上的星标会缺少一侧的尖角，只有强反差时才容许这类缺口。
                contrast = gray[star].mean() - gray[~star].mean()
                tolerance = .17 if contrast > .18 else .13
                if (support ^ star).mean() < tolerance and contrast > (.05 if (support ^ star).mean() < .08 else .07):
                    return box_left, t, r, d, "star"
            if max(w-r, h-d) > .7*b:
                continue
            if 2.45 < a/b < 2.95 and .024 < b/w < .045:
                # Grok 的斜杠穿过圆环。
                icon = cv2.resize(gray[:, :b], (37, 37))
                icon -= cv2.GaussianBlur(icon, (0, 0), 2)
                ring = np.zeros_like(icon)
                cv2.circle(ring, (18, 18), 11, 1, 2)
                cv2.line(ring, (5, 31), (31, 5), 1, 2)
                if icon.std() > .04 and cv2.matchTemplate(icon, ring, cv2.TM_CCOEFF_NORMED).item() > .35:
                    return box_left, t, r, d, "grok"
            if 2.25 < a/b < 2.5 and .039 < b/w < .055 and gray.min() > .76:
                # 浅色底上的千问。首字的长横贯穿左右，竖画下方两侧留空。
                mark = cv2.resize(mask[t:d, box_left:r], (24, 16))
                if (mark[10:13, 15:17].mean() < .35 and mark[7:9, 10:16].mean() > .6
                        and mark[10:13, 12:14].mean() > .4 and mark[11:14, 10:12].mean() < .25):
                    return box_left, t, r, d, "light"
    return None


def inset(original, mask=None) -> bool:
    return bool(_bounds(original) or _platform(original, mask) or _clipped_label(original))


def _detail(above, height):
    """从上方估计网点的纵向周期，只平移高频分量，保留底色渐变。"""
    import cv2
    import numpy as np

    band = above[-4 * height:]
    detail = band - cv2.GaussianBlur(band, (0, 0), .9)
    gray = detail.mean(2)
    # 避免把衣服等高反差轮廓当成纹理。
    strength = np.percentile(np.abs(gray), 75)
    if strength < .65 / 255 or len(band) < 3 * height:
        return 0
    limit = float(min(4 * strength, .2))
    sample = np.clip(gray, -limit, limit)
    scores = cv2.matchTemplate(sample[:-height], sample[-height:], cv2.TM_CCOEFF_NORMED)
    _, score, _, (_, j) = cv2.minMaxLoc(scores)
    if score < .3:
        return 0
    return np.clip(detail[j + height:j + 2 * height], -limit, limit)


def _under_star(patch, support):
    import cv2
    import numpy as np

    # 混入半透明白色时，各通道到白色的距离按同一比例缩短。
    # 用这个比例找回彩色轮廓，避免把星形掩膜的边缘也反混成黑线。
    gray = patch.mean(2)
    bright = patch[(~support) & (gray > .55)]
    dark = patch[(~support) & (gray < .43)]
    if min(len(bright), len(dark)) < .12*gray.size:
        return None
    if max(np.std(bright, axis=0).max(), np.std(dark, axis=0).max()) > .09:
        return None
    light, shade = np.median(bright, axis=0), np.median(dark, axis=0)
    if light.min() < .53 or light.max() > .88 or np.ptp(light) > .13 or np.ptp(shade) < .31:
        return None
    # 在两个邻域颜色张成的平面中分解不透明度，保留亚像素过渡。
    basis = np.stack([1-light, 1-shade])
    coeff = (1-patch) @ np.linalg.pinv(basis)
    opacity = 1-coeff.sum(2)
    if not .32 < np.percentile(opacity[support], 75) < .68:
        return None
    radius = max(2, len(patch)//9)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1,)*2)
    # 水印压低了色差。参照邻域峰值重建轮廓，反推的逐像素亮度含有星形压缩残影。
    chroma = shade.argmax(), shade.argmin()
    contrast = shade[chroma[0]] - shade[chroma[1]]
    tone = patch[..., chroma[0]] - patch[..., chroma[1]]
    peak = cv2.dilate(tone, kernel)
    visible = tone > np.clip(peak*.53, .25*contrast, .44*contrast)
    solid = cv2.morphologyEx(visible.astype(np.float32), cv2.MORPH_CLOSE, kernel)
    weight = cv2.GaussianBlur(solid, (0, 0), radius*.65)
    weight = np.clip((weight-.33)/.39, 0, 1)[..., None]
    return light + weight*(shade-light)


def repair_inset(original, clean, mask=None, network=None):
    import cv2
    import numpy as np

    bounds = _bounds(original) or _platform(original, mask) or _clipped_label(original)
    if not bounds:
        return clean
    box_left, t, r, b, kind = bounds
    result = clean.copy()
    block = result[t:b, box_left:r]
    if kind == "rim":
        background = clean[b:b+3, box_left:r].mean(0)
        block[:] = cv2.GaussianBlur(background[None], (5, 1), 1)
        return result
    if kind in ("grok", "star", "light", "bili"):
        region = mask[t:b, box_left:r] > 0
        if kind == "grok":
            if network is None:
                return clean
            block[region] = network[t:b, box_left:r][region]
        elif kind == "star":
            source = original[t:b, box_left:r]
            colors = _under_star(source, region)
            if colors is not None:
                alpha = cv2.GaussianBlur(region.astype(np.float32), (5, 5), 1)
                block += np.minimum(1., 2*alpha[..., None]) * (colors-block)
                return result
            # 丝带、衣角等斜边从星形两侧穿过，沿掩膜边缘插值。
            patch = original[t-3:b+3, box_left-3:r+3]
            pixels = np.rint(patch * 255).astype(np.uint8)
            area = np.pad(region.astype(np.uint8), 3)
            block[region] = cv2.inpaint(pixels, area, 3, cv2.INPAINT_NS)[area > 0] / 255
            if network is not None:
                block[region] = .6 * network[t:b, box_left:r][region] + .4 * block[region]
                # 星形中心是半透明白色。只在离笔画外沿足够远的地方还原底下的明暗分界。
                source = original[t:b, box_left:r]
                core = region & (source.min(2) > .4)
                if core.any() and np.ptp(source[core].mean(1)) > .18:
                    distance = cv2.distanceTransform(core.astype(np.uint8), cv2.DIST_L2, 5)
                    weight = np.clip((distance / (b-t) - .045) / .09, 0, 1)
                    opacity = min(.5, float(np.percentile(source[core], 5)))
                    recovered = np.clip((source - opacity) / (1 - opacity), 0, 1)
                    block += weight[..., None] * (recovered - block)
            # 低对比度星标落在光滑斜面上时，沿相邻两边的明暗分界插值。
            edge = np.concatenate((patch[:2].reshape(-1, 3), patch[-2:].reshape(-1, 3)))
            if np.ptp(edge, axis=0).max() < .35 and np.max(np.std(np.diff(patch[0], axis=0), axis=0)) < .012:
                upper = patch[:2, 3:-3].mean(0)
                lower = patch[-2:, 3:-3].mean(0)
                radius = (b-t)//2
                offsets = range(-radius, radius+1)
                errors = [np.mean(abs(upper[max(0,-i):len(upper)-max(0,i)] -
                                      lower[max(0,i):len(lower)-max(0,-i)])) for i in offsets]
                shift = int(np.argmin(errors))-radius
                if min(errors) < min(.018, .6 * errors[radius]) and abs(shift) > 1:
                    weight = np.linspace(0, 1, b-t+6, dtype=np.float32)[3:-3, None]
                    grid_x = np.arange(r-box_left, dtype=np.float32)[None]
                    def sample(row, xx):
                        return cv2.remap(row[None], xx, np.zeros_like(xx), cv2.INTER_LINEAR,
                                         borderMode=cv2.BORDER_REPLICATE)
                    u = grid_x-shift*weight
                    v = grid_x+shift*(1-weight)
                    blend = np.where((u < 0) | (u >= len(upper)-1), 1,
                                     np.where((v < 0) | (v >= len(lower)-1), 0, weight))[..., None]
                    interp = (1-blend)*sample(upper, u) + blend*sample(lower, v)
                    alpha = cv2.GaussianBlur(region.astype(np.float32), (0, 0), max(1., .045*(b-t)))
                    block += np.minimum(1., 2*alpha[..., None]) * (interp-block)
        elif kind == "light":
            edge = np.concatenate((original[t-2:t, box_left:r], original[b:b+2, box_left:r]))
            if np.max(edge.std((0, 1))) < .015:
                color = np.median(edge, axis=(0, 1))
                radius = max(1, (b-t)//10)
                near = cv2.dilate(region.astype(np.uint8), np.ones((2*radius+1,)*2, np.uint8))
                holes = (near > 0) & (np.min(block - color, axis=2) > .02)
                block[region | holes] = color
        else:
            # 顶部账号下方常有竖直的窗框、灯柱。
            rows = original[b:b+3, box_left:r].mean(0)
            values = np.broadcast_to(rows, block.shape).copy()
            # 暗场景中，右侧的一小段亮边不能铺满整条署名。
            if rows.max() < .15 and t >= 3 and original[t-3:t, box_left:r].max() < .2:
                upper = original[t-3:t, box_left:r].mean(0)
                weight = np.linspace(0, 1, b-t+2, dtype=np.float32)[1:-1, None, None]
                block[region] = (upper + weight * (rows-upper))[region]
                return result
            # 在同色底上延伸右边的横线，遇到竖框即停。
            if r + 3 < clean.shape[1]:
                side = clean[t:b, r:r+3].mean(1)
                similar = np.max(abs(rows - clean[b:b+3, r:r+3].mean((0, 1))), axis=1) < .08
                run = np.logical_and.accumulate(similar[::-1])[::-1]
                values[:, run] = side[:, None]
            block[region] = values[region]
        return result
    if kind == "cut":
        # 被内框切断的文字下方没有可用样本，延续上方轮廓和亮度斜率。
        # 低反差压缩噪声不能沿列拉成竖线。用每段轮廓自身的水平位移延续斜边。
        strip = clean[t-8:t, box_left:r]
        smooth = cv2.bilateralFilter(strip, 5, .09, 1.5)
        result[t-2:t, box_left:r] = smooth[-2:]
        upper, lower = smooth[0], smooth[-1]
        grad = np.gradient((upper + lower).mean(1) / 2)
        delta = (lower - upper).mean(1)
        def local(values):
            return cv2.GaussianBlur(values[None], (9, 1), 2)[0]
        motion = np.clip(-local(grad * delta) / (local(grad ** 2) + .0005), -4, 4)
        cols = np.arange(r-box_left, dtype=np.float32)[None]
        def sample(line, position):
            return cv2.remap(line[None], position, np.zeros_like(position), cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_REPLICATE)
        step = np.arange(1, b-t+1, dtype=np.float32)[:, None] / (len(strip)-1)
        aligned = sample(upper, cols - motion)
        slope = np.clip(lower - aligned[0], -.08, .08)
        coords = cols - step * motion
        block[:] = np.clip(sample(lower, coords) + step[..., None] * sample(slope, coords), 0, 1)
        # 缩略图压缩会把白字的轮廓扩散到内框外。外框均匀时只平滑紧贴的几行。
        rim = result[b:b+9, box_left:r]
        if len(rim) >= 7 and np.max(rim.std(axis=(0, 1))) < .035:
            background = cv2.GaussianBlur(rim[-3:].mean(0)[None], (7, 1), 1.6)
            blend = np.clip((np.arange(len(rim)) - 5) / (len(rim) - 6), 0, 1)
            rim[:] = background + blend[:, None, None] * (rim-background)
        return result
    if kind in ("dots", "grid", "line", "account"):
        above = clean[:t, box_left:r]
        high = _detail(above, b - t) if kind != "account" else 0
        a = cv2.GaussianBlur(above[-3:], (3, 3), .85)[-1]
        z = cv2.GaussianBlur(clean[b:b+2, box_left:r], (3, 3), .85)[0]
        weight = np.linspace(0, 1, b-t+2, dtype=np.float32)[1:-1, None, None]
        if kind == "grid":
            z = a = np.median(above[-3:], axis=(0, 1))
        if kind == "line":
            # 投影覆盖了字形上下几行。用背景的中位数估计明度，避开贴近字的手脚。
            backdrop = np.median(above[-6:], axis=(0, 1))
            sides = np.stack([clean[t:b, box_left-2:box_left].mean(1), clean[t:b, r:r+2].mean(1)])
            # 深色主体与浅色背景交界时，最底一行常混入外框色。
            # 从字下方第一行干净像素过渡，保持两侧原有的明暗分界。
            lower = clean[b-2:b, box_left:r]
            if (backdrop.mean() < .5 and np.ptp(a.mean(1)) > .45
                    and lower.mean(2).max() < .5):
                ramp = np.linspace(0, 1, b-t, dtype=np.float32)[1:-1, None, None]
                block[:-2] = a + ramp * (lower.mean(0)-a)
                return result
            if np.max(np.abs(sides[0] - sides[1])) < .09:
                # 两侧同色时沿水平方向接续渐变，叠回前面估计的网点。
                band = cv2.GaussianBlur(sides.mean(0)[:, None], (1, 5), 1.2)
                band = band * .7 + (a + weight * (z-a)) * .3
                block[:] = np.clip(band + high, 0, 1)
                return result
            if backdrop.mean() > .78:
                a = np.maximum(a, backdrop - .012)
                z = np.maximum(z, backdrop - .035)
            else:
                a = np.clip(a, z - .10, z + .10)
                weight = 1 - (1-weight)**3
            keep = (clean[t:b, box_left:r].mean(2) < .68) & (backdrop.mean() > .78)
            # 离散暗点属于字的阴影，只有与主体相连的暗部需要保留。
            keep = cv2.morphologyEx(keep.astype(np.uint8), cv2.MORPH_OPEN,
                                    np.ones((3, 2), np.uint8)).astype(bool)
            block[~keep] = np.clip(a + weight * (z-a) + high, 0, 1)[~keep]
            return result
        block[:] = np.clip(a + weight * (z-a) + high, 0, 1)
        return result
    # 仅取内框附近的一小块计算，写回时保持遮罩外的浮点像素不变。
    pad = max(2, round(3 * len(clean) / 261))
    x, y = max(0, box_left - pad), max(0, t - pad)
    patch = clean[y:b + pad, x:r + pad]
    mask = np.zeros(patch.shape[:2], np.uint8)
    mask[t - y:b - y, box_left - x:r - x] = 1
    pixels = np.rint(patch * 255).astype(np.uint8)
    repaired = cv2.inpaint(pixels, mask, pad, cv2.INPAINT_NS)
    result[t:b, box_left:r] = repaired[t - y:b - y, box_left - x:r - x] / 255
    return result
