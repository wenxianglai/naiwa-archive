"""融合本地视觉特征和检测分数，给出审核建议。"""
import json
import math
from importlib import import_module
from pathlib import Path

from scripts.naiwa_vision import DIMENSION, Encoder, file_hash


class ReviewHead:
    def __init__(self, crawl: Path):
        try:
            self.np = import_module("numpy")
            spec = json.loads((crawl / "review.json").read_text(encoding="utf-8"))
            if spec["format"] != "naiwa-review-svm-v1":
                raise ValueError("不支持的审核模型版本")
            self.detector_version = spec["detector_version"]
            if not isinstance(self.detector_version, str) or not self.detector_version.strip():
                raise ValueError("检测器版本无效")
            self.low, self.high = spec["low"], spec["high"]
            self.detector_weight = spec["detector_weight"]
            params = (self.low, self.high, self.detector_weight)
            if not all(type(x) in (int, float) and math.isfinite(x) for x in params) or self.low >= self.high:
                raise ValueError("审核阈值或检测权重无效")

            weights = crawl / "review.npz"
            encoder = crawl / "naiwa-vision.onnx"
            if file_hash(weights) != spec["weights_sha256"]:
                raise ValueError("审核权重摘要不匹配")
            if file_hash(encoder) != spec["encoder_sha256"]:
                raise ValueError("编码器摘要不匹配")
            with self.np.load(weights, allow_pickle=False) as data:
                self.support = self._vectors(data["support"])
                self.coef = self._numbers(data["coef"])
                bias = self._numbers(data["bias"])
            if not len(self.support) or self.coef.shape != (len(self.support),) or bias.shape != ():
                raise ValueError("审核权重维度无效")
            self.bias = bias.item()
            self.encoder = Encoder(encoder)
        except ImportError as exc:
            raise ValueError("请安装 requirements-vision.txt 中的依赖") from exc
        except Exception as exc:
            raise ValueError(f"无法加载审核模型：{exc}") from exc

    def _numbers(self, values):
        np = self.np
        array = np.asarray(values)
        if array.dtype.kind not in "iuf":
            raise ValueError("审核模型需要实数")
        array = np.asarray(array, dtype=np.float64)
        if not np.isfinite(array).all():
            raise ValueError("审核模型需要有限数")
        return array

    def _vectors(self, values):
        vectors = self._numbers(values)
        if vectors.ndim != 2 or vectors.shape[1] != DIMENSION:
            raise ValueError(f"图像特征必须为 {DIMENSION} 维向量")
        if (abs(self.np.linalg.norm(vectors, axis=1) - 1) > 1e-4).any():
            raise ValueError("图像特征需要先归一化")
        return vectors

    def score(self, vectors, detector_scores):
        """按行返回有符号的决策值。每个单位向量对应一个检测分数。"""
        np = self.np
        x = self._vectors(vectors)
        scores = self._numbers(detector_scores)
        if scores.shape != (len(x),) or (scores < 0).any() or (scores > 1).any():
            raise ValueError("每张图片需要一个 0 到 1 之间的检测分数")
        result = np.empty(len(x), dtype=np.float64)
        for start in range(0, len(x), 512):
            rows = slice(start, start + 512)
            # 单位向量的高斯核为 exp(2 * (x·z - 1))。
            kernel = np.exp(2 * (x[rows] @ self.support.T - 1))
            result[rows] = kernel @ self.coef + self.bias
        result += self.detector_weight * (scores - 0.5)
        if not np.isfinite(result).all():
            raise ValueError("审核分数无效")
        return result

    def classify(self, raw: bytes, detector_score: float, detector_version: str) -> tuple[str, float]:
        if not isinstance(detector_version, str) or detector_version != self.detector_version:
            raise ValueError("检测器版本与审核模型不匹配")
        if not isinstance(raw, bytes) or not raw:
            raise ValueError("需要图片字节")
        try:
            vectors = self.encoder.encode([raw])
        except Exception as exc:
            raise ValueError(f"无法提取图像特征：{exc}") from exc
        value = float(self.score(vectors, [detector_score])[0])
        answer = "no" if value < self.low else "yes" if value >= self.high else "unsure"
        return answer, value
