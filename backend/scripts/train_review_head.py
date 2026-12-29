"""用分组标注的本地特征训练审核模型，在新目录中输出 review.npz 和 review.json。"""
import argparse
import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from zipfile import BadZipFile

from scripts.naiwa_vision import DIMENSION, file_hash

np = import_module("numpy")


def _load(path: Path):
    data = np.load(path, allow_pickle=False)
    keys = ("x", "y", "groups", "detector")
    if isinstance(data, np.ndarray):
        raise ValueError("训练数据需要 NPZ 文件")
    with data:
        if not set(keys).issubset(data.files):
            raise ValueError("训练数据需要 x、y、groups 和 detector")
        x, y, groups, detector = (data[key] for key in keys)
    if not all(isinstance(a, np.ndarray) for a in (x, y, groups, detector)):
        raise ValueError("训练数据必须是 NumPy 数组")
    if any(a.dtype.kind not in "iuf" or not np.isfinite(a).all() for a in (x, y, detector)):
        raise ValueError("图像特征、标签和检测分数必须是有限实数")
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 2 or x.shape[1] != DIMENSION or not len(x):
        raise ValueError(f"需要至少一个 {DIMENSION} 维向量")
    if (abs(np.linalg.norm(x, axis=1) - 1) > 1e-4).any():
        raise ValueError("图像特征需要先归一化")
    if y.shape != (len(x),) or not ((y == 0) | (y == 1)).all():
        raise ValueError("每张图片需要一个 0 或 1 标签")
    if groups.shape != (len(x),) or groups.dtype.kind not in "iu":
        raise ValueError("每张图片需要一个整数分组编号")
    if detector.shape != (len(x),) or (detector < 0).any() or (detector > 1).any():
        raise ValueError("每张图片需要一个 0 到 1 之间的检测分数")
    seen: dict[bytes, tuple[int, int]] = {}
    for row, group, label in zip(x, groups, y):
        # 加零消除正负零在字节表示上的差异。
        key = sha256(row + 0.0).digest()
        if seen.setdefault(key, (group, label)) != (group, label):
            raise ValueError("相同特征的分组或标签不一致")
    return x, y.astype(np.float64), groups, detector.astype(np.float64)


def _kernel(x, support):
    kernel = x @ support.T
    kernel -= 1
    kernel *= 2
    return np.exp(kernel, out=kernel)


def _fit(x, y):
    positive = y == 1
    n_pos = int(positive.sum())
    n_neg = len(y) - n_pos
    if not n_pos or not n_neg:
        raise ValueError("每折的训练集需要同时包含两类图片")

    # 按类别频数的平方根调节误判代价。
    majority = max(n_pos, n_neg)
    lower = np.where(positive, 0, -2 * (majority / n_neg) ** 0.5)
    upper = np.where(positive, 2 * (majority / n_pos) ** 0.5, 0)
    kernel = _kernel(x, x)
    coef = np.zeros_like(y)
    gradient = 2 * y - 1
    # 每轮让两个对偶系数一增一减，保持系数之和为零。
    for _ in range(max(1000, 100 * len(x))):
        i = np.where(coef < upper - 1e-12, gradient, -np.inf).argmax()
        j = np.where(coef > lower + 1e-12, gradient, np.inf).argmin()
        gap = gradient[i] - gradient[j]
        if gap <= 1e-4:
            bias = (gradient[i] + gradient[j]) / 2
            used = coef != 0
            return x[used], coef[used], bias
        curvature = kernel[i, i] + kernel[j, j] - 2 * kernel[i, j]
        step = min(upper[i] - coef[i], coef[j] - lower[j], gap / max(curvature, 1e-12))
        coef[i] += step
        coef[j] -= step
        gradient -= step * (kernel[i] - kernel[j])
    raise RuntimeError("支持向量机未在迭代上限内收敛")


def _out_of_fold(x, y, groups):
    folds = np.array([int(sha256(str(g).encode()).hexdigest()[:8], 16) % 5 for g in groups])
    scores = np.empty(len(y))
    for fold in range(5):
        test = folds == fold
        if not test.any():
            continue
        support, coef, bias = _fit(x[~test], y[~test])
        indices = np.where(test)[0]
        for start in range(0, len(indices), 512):
            rows = indices[start:start + 512]
            scores[rows] = _kernel(x[rows], support) @ coef + bias
    return scores


def _calibrate(scores, y, detector):
    # 先最大化拦下的负例数，平手时取正负间隔最大、检测权重最小的方案。
    candidates = []
    for weight in np.arange(0.0, 1.51, 0.05):
        mixed = scores + weight * (detector - 0.5)
        minimum = float(mixed[y == 1].min())
        low = min(0.0, minimum - 0.01)
        negative = np.sort(mixed[y == 0])
        count = int((negative < low).sum())
        gap = minimum - negative[count - 1]
        candidates.append((count, gap, float(-weight), low))
    _, _, inverse, low = max(candidates)
    return -inverse, low


def train(data: Path, output: Path, encoder: Path, detector_version: str) -> dict:
    if output.exists():
        raise FileExistsError(f"输出目录已存在：{output}")
    if not isinstance(detector_version, str) or not detector_version.strip():
        raise ValueError("检测器版本不能为空")
    encoder_hash = file_hash(encoder)
    x, y, groups, detector = _load(data)
    weight, low = _calibrate(_out_of_fold(x, y, groups), y, detector)
    support, coef, bias = _fit(x, y)

    output.mkdir(parents=True)
    weights = output / "review.npz"
    with weights.open("xb") as stream:
        np.savez(stream, support=support, coef=coef, bias=bias)
    spec = dict(format="naiwa-review-svm-v1", encoder_sha256=encoder_hash,
                detector_version=detector_version, weights_sha256=file_hash(weights),
                low=low, high=0.5, detector_weight=weight)
    with (output / "review.json").open("x", encoding="utf-8") as stream:
        json.dump(spec, stream, allow_nan=False)
    return spec


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="包含 x、y、groups、detector 的 NPZ 文件")
    parser.add_argument("output", type=Path, help="尚不存在的输出目录")
    parser.add_argument("--encoder", required=True, type=Path, help="提取特征时使用的编码器文件")
    parser.add_argument("--detector-version", required=True, help="生成检测分数的检测器版本")
    args = parser.parse_args(argv)
    try:
        spec = train(args.data, args.output, args.encoder, args.detector_version)
    except (OSError, ValueError, RuntimeError, BadZipFile, EOFError) as exc:
        parser.error(str(exc))
    print(json.dumps(spec))


if __name__ == "__main__":
    main()
