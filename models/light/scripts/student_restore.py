"""按块运行轻量水印和清晰度模型，限制大图的内存占用。"""

import cv2
import numpy as np
from PIL import Image
from student_core import THREADS, net, run

ERASE, GROW4, GROW2 = "restore_erase", "restore_grow4", "restore_grow2"


def to_array(im):
    return np.asarray(im, np.float32) / 255


def to_image(a):
    return Image.fromarray(np.rint(np.clip(a, 0, 1) * 255).astype(np.uint8))


def resize(a, h, w):
    if a.shape[:2] == (h, w):
        return a
    return np.clip(
        np.stack(
            [
                np.asarray(
                    Image.fromarray(np.ascontiguousarray(a[..., i]), "F").resize((w, h), Image.BICUBIC)
                )
                for i in range(a.shape[2])
            ],
            -1,
        ),
        0,
        1,
    )


def pad(a, top, bottom, left, right):
    return cv2.copyMakeBorder(a, top, bottom, left, right, cv2.BORDER_REPLICATE)


def layers(a):
    return np.ascontiguousarray(a.transpose(2, 0, 1)[None], np.float32)


def tiled(name, a, times, tile, edge, unit):
    h, w = a.shape[:2]
    ny, nx = (-(-h // tile), -(-w // tile))
    th, tw = (-(-v // (n * unit)) * unit for v, n in ((h, ny), (w, nx)))
    big = pad(a, edge, edge + ny * th - h, edge, edge + nx * tw - w)
    out = np.empty((h * times, w * times, 3), np.float32)
    for i in range(ny):
        for j in range(nx):
            top, left = (i * th, j * tw)
            bottom, right = min(top + th, h), min(left + tw, w)
            y = run(name, layers(big[top : top + th + 2 * edge, left : left + tw + 2 * edge]))[0][0]
            out[top * times : bottom * times, left * times : right * times] = y[
                :, edge * times : (edge + bottom - top) * times, edge * times : (edge + right - left) * times
            ].transpose(1, 2, 0)
    return np.clip(out, 0, 1, out=out)


class Restore:
    def __init__(self, erase=ERASE, grow4=GROW4, grow2=GROW2, library=None):
        self.nets = (erase, grow4, grow2)
        cv2.setNumThreads(THREADS)
        for name in self.nets:
            net(name)

    def look(self, a):
        h, w = a.shape[:2]
        y, z = run(self.nets[0], layers(pad(a, 0, -h % 16, 0, -w % 16)))
        return (np.clip(y[0].transpose(1, 2, 0)[:h, :w], 0, 1), z[0, 0, :h, :w])

    def erase(self, x, longest=1024):
        h, w = x.shape[:2]
        k = 1.33 if max(h, w) <= 500 else min(1, longest / max(h, w))
        y, z = self.look(resize(x, max(1, round(h * k)), max(1, round(w * k))) if k != 1 else x)
        mark = cv2.dilate((z > 0).astype(np.float32), np.ones((3, 3)))
        if not mark.any():
            return (x, np.zeros((h, w), np.float32))
        if k != 1:
            y, mark = (resize(y, h, w), cv2.resize(mark, (w, h), interpolation=cv2.INTER_LINEAR))
        return (x + (y - x) * mark[..., None], mark)

    def four(self, x):
        return tiled(self.nets[1], x, 4, 256, 24, 4)

    def two(self, x):
        return tiled(self.nets[2], x, 2, 512, 48, 8)

    def grow(self, x, h, w):
        have, want = (max(x.shape[:2]), max(h, w))
        k = want / have
        if k <= 1.05:
            return resize(x, h, w)
        if k < 3:
            m = max(want / 2, min(have, want * 0.625)) / want
            return resize(self.two(resize(x, round(h * m), round(w * m))), h, w)
        y = self.four(x)
        return resize(y, h, w) if k <= 4.4 else resize(self.two(resize(y, round(h / 2), round(w / 2))), h, w)
