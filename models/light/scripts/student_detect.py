"""奶蛙识别。动画最多抽八帧，无法识别时保留待审。"""

import json

import cv2
import numpy as np
from PIL import Image, ImageOps
from student_core import MODELS, net, run, sigmoid

FRAMES = 8
cv2.setNumThreads(1)


def frames(path):
    with Image.open(path) as im:
        n = getattr(im, "n_frames", 1)
    return sorted({round(i * (n - 1) / (FRAMES - 1)) for i in range(FRAMES)})


def open_picture(path, frame=0):
    with Image.open(path) as im:
        if frame:
            im.seek(frame)
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            white = Image.new("RGBA", im.size, "white")
            im = Image.alpha_composite(white, im)
        return im.convert("RGB")


def letterbox(im, size, square=False):
    h, w = im.shape[:2]
    r = min(size / h, size / w)
    nw, nh = (max(round(w * r), 1), max(round(h * r), 1))
    dw, dh = (size - nw, size - nh)
    if not square:
        dw, dh = (dw % 32, dh % 32)
    if (w, h) != (nw, nh):
        im = cv2.resize(im, (nw, nh), interpolation=cv2.INTER_LINEAR)
    x, y = (round(dw / 2 - 0.1), round(dh / 2 - 0.1))
    out = np.full((nh + dh, nw + dw, 3), 114, np.uint8)
    out[y : y + nh, x : x + nw] = im
    return out.transpose(2, 0, 1)[None]


class Checker:
    def __init__(self):
        self.config = json.loads((MODELS / "detect.json").read_text(encoding="utf8"))
        self.name = self.config["file"]
        net(self.name)

    def check(self, path):
        indices = frames(path)
        score, margin = 0.0, -np.inf
        for index in indices:
            image = np.asarray(open_picture(path, index))
            data = letterbox(image, self.config["size"], self.config["square"])
            edges, logits, value = run(self.name, data)
            if not all(np.isfinite(v).all() for v in (edges, logits, value)):
                raise ValueError("模型输出无效")
            # 审核只需要最高分。检测框去重总会保留分数最高的框。
            peak = float(sigmoid(logits.astype(np.float32)).max())
            if peak > 0.01:
                score = max(score, peak)
            margin = max(margin, float(value.item()))

        ordinary = margin < self.config["reject_cut"]
        if len(indices) == 1 and np.all(image == image[0, 0]):
            answer = "no"
        elif score >= self.config["high"]:
            answer = "unsure" if ordinary else "yes"
        else:
            answer = "no" if ordinary and len(indices) == 1 else "unsure"
        return {"answer": answer, "score": round(score, 4)}
