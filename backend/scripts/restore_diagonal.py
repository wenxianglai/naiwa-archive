"""检测居中的固定像素斜网址。只在笔画附近逆转透明叠印。"""
from functools import lru_cache
from pathlib import Path

import cv2  # type: ignore[import-not-found]
import numpy as np
from PIL import Image


@lru_cache(maxsize=1)
def _stencil():
    # 两个通道分别表示亮度、色度的叠印不透明度。压缩后的色度笔画更宽。
    with Image.open(Path(__file__).with_name("diagonal_opacity.png")) as image:
        opacity = np.asarray(image, np.float32) / 255
    light = opacity[..., 0]
    template = light - cv2.GaussianBlur(light, (0, 0), 1.35)
    support = cv2.dilate((light > .025).astype(np.uint8), np.ones((5, 5), np.uint8))
    return opacity[..., [0, 1, 1]], template, support


def _center(image, scale):
    h, w = image.shape[:2]
    x = ((w // scale + 1) // 2 - 64) * scale
    y = ((h // scale + 1) // 2 - 65) * scale
    return image[y:y + 128 * scale, x:x + 128 * scale]


def _scores(gray):
    # 分段计算笔画相关度。前半段已经擦掉时，余下的字母仍能独立触发拦截。
    _, template, _ = _stencil()
    strokes = np.clip(gray - cv2.GaussianBlur(gray, (0, 0), 1.35), -.085, .085)
    ink = abs(template) > .012

    def sums(values):
        return values.reshape(128, 8, 16).sum(axis=(0, 2))

    energy = np.maximum(sums(ink * strokes**2), sums(ink) * .012**2)
    return sums(strokes * template) / np.sqrt(sums(template**2) * energy)


def locate(image):
    """原图及放大后的成品均需检查。单个轮廓相似的图案不算网址。"""
    for scale in (1, 2, 4):
        if min(image.shape[:2]) < 132 * scale:
            break
        patch = _center(image, scale)
        if scale != 1:
            patch = cv2.resize(patch, (128, 128), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY) if patch.ndim == 3 else patch
        scores = _scores(gray)
        if np.count_nonzero(scores > .42) >= 2:
            return scale
    return None


def complete(image):
    """暗底缺少笔画时不能逆叠印，否则会在干净处制造黑字或透明孔洞。"""
    patch = _center(image, 1)
    gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY) if patch.ndim == 3 else patch
    ink = _stencil()[0][..., 0]
    weight = ink.reshape(128, 8, 16).sum(axis=(0, 2))
    contrast = ((1 - gray) * ink).reshape(128, 8, 16).sum(axis=(0, 2)) / weight
    # 白底上的白字或完全不透明的区域本来就几乎没有可检测的对比度。
    return bool(np.all((_scores(gray) >= .20) | (contrast < .10)))


def remove(original, cleaned):
    """在原分辨率还原亮度和色度，保留笔画下的纹理与轮廓。"""
    opacity, _, support = _stencil()
    patch = _center(original, 1)
    ycc = cv2.cvtColor(patch, cv2.COLOR_RGB2YCrCb)
    white = np.array([1, .5, .5], np.float32)
    restored = white - (white - ycc) / (1 - opacity)
    rgb = np.clip(cv2.cvtColor(restored, cv2.COLOR_YCrCb2RGB), 0, 1)
    # 平坦处抑制压缩噪点。局部明暗变化越丰富，越要保留底图的发丝、织纹和细线。
    smooth = cv2.bilateralFilter(cv2.medianBlur(rgb, 3), 9, .18, 4)
    denoised = cv2.cvtColor(smooth, cv2.COLOR_RGB2YCrCb)
    light = cv2.GaussianBlur(restored[..., 0], (0, 0), .75)
    mean = cv2.GaussianBlur(light, (0, 0), 1.4)
    variance = cv2.GaussianBlur(light**2, (0, 0), 1.4) - mean**2
    detail = np.clip((np.sqrt(np.maximum(variance, 0)) - .009) / .024, 0, 1)
    denoised[..., 0] += (restored[..., 0] - denoised[..., 0]) * detail
    denoised[..., 1:] += (restored[..., 1:] - denoised[..., 1:]) * (.25 * detail[..., None])
    filtered = cv2.cvtColor(denoised, cv2.COLOR_YCrCb2RGB)
    result = cleaned.copy()
    target = _center(result, 1)
    target[support > 0] = filtered[support > 0]
    return result


def remove_alpha(alpha):
    """透明贴纸上的字也可能只留在透明通道，不能把旧的字形贴回去。"""
    opacity, _, support = _stencil()
    result = alpha.copy()
    patch = _center(result, 1)
    # 不能跨越贴纸边界插值，否则轮廓会向透明区突出。
    ink = opacity[..., 0]
    restored = (patch - ink) / (1 - ink)
    selected = ((support > 0) | (ink > 0)) & (patch < .99)
    clear = cv2.erode(patch, np.ones((7, 7), np.uint8)) == 0
    patch[selected] = np.where(clear & (restored < .16), 0, restored)[selected]
    return result
