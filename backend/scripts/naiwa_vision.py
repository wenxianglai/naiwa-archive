"""只加载本地编码器和 JSON 线性分类头。训练和爬虫使用同一套图像处理。"""
import hashlib
import json
import math
from importlib import import_module
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps


FORMAT = "naiwa-siglip2-base-224-v1"
DIMENSION = 768


def file_hash(path: Path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


class Encoder:
    def __init__(self, path: Path):
        self.np = import_module("numpy")
        ort = import_module("onnxruntime")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])

    def pixels(self, raw: bytes):
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 25_000_000 or getattr(image, "is_animated", False):
                raise ValueError("需要不超过 2500 万像素的静态图片")
            with ImageOps.exif_transpose(image) as still:
                rgba = still.convert("RGBA").resize((224, 224), Image.Resampling.BILINEAR)
        white = Image.new("RGB", rgba.size, "white")
        white.paste(rgba, mask=rgba.getchannel("A"))
        return self.np.asarray(white, dtype=self.np.float32).transpose(2, 0, 1) / 127.5 - 1

    def encode(self, images: list[bytes]):
        np = self.np
        pixels = np.stack([self.pixels(raw) for raw in images])
        features = self.session.run(["embedding"], {"pixels": pixels})[0]
        norm = np.linalg.norm(features, axis=1, keepdims=True)
        if features.shape != (len(images), DIMENSION) or not np.isfinite(norm).all() or (norm <= 0).any():
            raise ValueError("视觉特征无效")
        return features / norm


class Classifier:
    def __init__(self, encoder: Encoder, weights, intercept: float, threshold: float):
        self.encoder = encoder
        self.weights = encoder.np.asarray(weights, dtype=encoder.np.float64)
        self.intercept = intercept
        self.threshold = threshold

    def __call__(self, raw: bytes) -> float:
        vector = self.encoder.encode([raw])[0]
        value = float(vector @ self.weights) + self.intercept
        if not math.isfinite(value):
            raise ValueError("视觉分类结果无效")
        return 1 / (1 + math.exp(-max(-60.0, min(value, 60.0))))


def load_filter(model: Path) -> Classifier:
    try:
        spec = json.loads(model.read_text(encoding="utf-8"))
        if spec["format"] != FORMAT:
            raise ValueError("不支持的视觉模型版本")
        weights = spec["weights"]
        threshold, intercept = spec["threshold"], spec["intercept"]
        if (not isinstance(weights, list) or len(weights) != DIMENSION or
                not all(type(x) in (int, float) and math.isfinite(x) for x in [threshold, intercept, *weights])
                or not 0 < threshold < 1):
            raise ValueError("分类参数无效")
        encoder = model.with_suffix(".onnx")
        if file_hash(encoder) != spec["encoder_sha256"]:
            raise ValueError("编码器摘要与分类头不匹配")
        return Classifier(Encoder(encoder), weights, intercept, threshold)
    except ImportError as exc:
        raise ValueError("请安装 requirements-vision.txt 中的依赖") from exc
    except Exception as exc:
        raise ValueError(f"无法加载奶蛙视觉模型：{exc}") from exc
