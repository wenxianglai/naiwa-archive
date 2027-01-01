"""识别在右下边缘截断的白色 www.CRYING.com，其他配字不处理。"""

from functools import lru_cache


@lru_cache(maxsize=1)
def _letters():
    import cv2  # type: ignore[import-not-found]
    import numpy as np

    # 描出在画面内可见的笔画，保留字距及大小写差异。
    mask = np.zeros((56, 648), np.uint8)

    def stroke(*points, width=2.5):
        line = np.rint((np.array(points) + .5) * 4).astype(np.int32)
        cv2.polylines(mask, [line], False, 255, round(width * 4))

    for x in (1, 15, 29.5):
        stroke((x, 6), (x + 2.5, 15), (x + 5.5, 6), (x + 8, 15), (x + 11, 6), width=1.5)
    for x in (51, 115):
        stroke((x + 10, 1), (x + 6, .5), (x + 2, 2.5), (x, 6), (x, 11), (x + 2, 15))
    stroke((65, 14), (65, .5), (70, .5), (73, 3), (73, 7), (70, 9), (65, 9))
    stroke((69, 9), (73, 14))
    stroke((78, 0), (83, 9), (87.5, 0))
    stroke((83, 9), (83, 14))
    stroke((93, 0), (93, 14))
    stroke((100, 14), (100, 0), (109, 14), (109, 0), width=2)
    stroke((120, 9), (124, 9), (124, 14), width=2)
    for x in (136.5, 145.5):
        stroke((x, 14), (x, 9), (x + 2, 6.5), (x + 6, 6.5), width=1.5)
    stroke((151, 6.5), (153.5, 9), (153.5, 14), width=1.5)
    stroke((157.5, 6), (157.5, 14), width=1.5)
    return cv2.resize(mask, (162, 14), interpolation=cv2.INTER_AREA).astype(np.float32) / 255


def _scale(original):
    import cv2

    for scale in (1, 2, 4):
        if original.shape[0] < 30 * scale or original.shape[1] < 174 * scale:
            break
        patch = original[-14 * scale:, -162 * scale:]
        if scale > 1:
            patch = cv2.resize(patch, (162, 14), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY) if patch.ndim == 3 else patch
        if gray.max() < .8 or gray.std() < .04:
            continue
        # 域名本身也可能是配字，前后两段小写字母必须同时出现。
        if all(cv2.matchTemplate(gray[:, a:b], _letters()[:, a:b], cv2.TM_CCOEFF_NORMED)[0, 0] > .58
               for a, b in ((0, 44), (48, 128), (134, 162))):
            return scale
    return None


def footer(original) -> bool:
    return _scale(original) is not None


def repair_footer(original, clean):
    import cv2
    import numpy as np

    scale = _scale(original)
    if not scale:
        return clean
    # 截断的字没有下沿可供插值，仅在上方背景平坦时延伸底色并羽化阴影。
    patch = clean[-30 * scale:, -174 * scale:]
    above = patch[:8 * scale]
    smooth = cv2.GaussianBlur(above, (0, 0), 2 * scale)
    if np.max(np.abs(above - smooth)) > .08:
        return clean
    # 检查羽化区，避免抹掉紧贴字头的横线。
    margin = patch[:16 * scale - scale // 2]
    if np.max(np.abs(margin - cv2.GaussianBlur(margin, (0, 0), 2 * scale))) > .16:
        return clean
    color = smooth[-1:]
    y, x = np.ogrid[:patch.shape[0], :patch.shape[1]]
    weight = np.clip(np.minimum((y / scale - 8) / 6, x / (11 * scale)), 0, 1).astype(np.float32)
    result = clean.copy()
    result[-30 * scale:, -174 * scale:] += weight[..., None] * (color - patch)
    return result
