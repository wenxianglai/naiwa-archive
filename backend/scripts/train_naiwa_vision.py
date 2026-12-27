"""用已核对的本地标注训练二分类头。训练、验证、测试和跨来源测试按组隔离。"""
import argparse
import json
import shutil
from collections import Counter
from importlib import import_module
from io import BytesIO
from itertools import product
from pathlib import Path

from PIL import Image, ImageOps

from scripts.naiwa_vision import Encoder, FORMAT, file_hash


def load_rows(manifest: Path):
    seen: dict[str, dict] = {}
    for row in json.loads(manifest.read_text("utf-8-sig")):
        if row["label"] == "exclude":
            continue
        if row["label"] not in ("naiwa", "nailong"):
            raise ValueError("仅接受 naiwa、nailong 或 exclude")
        if type(row.get("detail", False)) is not bool:
            raise ValueError("detail 必须是布尔值")
        path = (manifest.parent / row["path"]).resolve()
        digest = file_hash(path)
        if row.get("sha256", digest) != digest:
            raise ValueError(f"图片内容已改变：{path.name}")
        if digest in seen:
            if seen[digest]["label"] != row["label"]:
                raise ValueError(f"同图标签冲突：{path.name}")
            if seen[digest].get("detail", False) != row.get("detail", False):
                raise ValueError(f"同图局部标注冲突：{path.name}")
            if seen[digest].get("split") != row.get("split") or seen[digest].get("external") != row.get("external"):
                raise ValueError(f"同图划分冲突：{path.name}")
            continue
        seen[digest] = dict(row, path=str(path), sha256=digest)
    return list(seen.values())


def features(rows, encoder_path, cache):
    np = import_module("numpy")
    cache = cache / file_hash(encoder_path)
    cache.mkdir(exist_ok=True, parents=True)
    files = [cache / (row["sha256"] + ".npy") for row in rows]
    missing = [i for i, f in enumerate(files) if not f.exists()]
    if missing:
        encoder = Encoder(encoder_path)
    for start in range(0, len(missing), 12):
        batch = missing[start:start + 12]
        vectors = encoder.encode([Path(rows[i]["path"]).read_bytes() for i in batch])
        for i, v in zip(batch, vectors):
            np.save(files[i], v)
    return np.stack([np.load(f, allow_pickle=False) for f in files]).astype("float64")


def groups_for(rows, x):
    # 传递闭包合并人工指定的同模板组和编码器极接近的图片，不用标签挑选测试图片。
    np = import_module("numpy")
    parent = list(range(len(rows)))

    def find(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first: dict[str, int] = {}
    for i, row in enumerate(rows):
        key = row.get("group") or row["sha256"]
        parent[i] = find(first.setdefault(key, i))
    for start in range(0, len(rows), 256):
        scores = x[start:start + 256] @ x.T
        for offset, j in zip(*np.where(scores >= 0.96)):
            i = start + int(offset)
            if j < i:
                parent[find(i)] = find(int(j))
    return np.array([find(i) for i in range(len(rows))])


def split(rows, y, groups):
    np = import_module("numpy")
    if any("split" in r for r in rows):
        if any(r.get("external") and r.get("split") not in ("external", "overlap") for r in rows):
            raise ValueError("外部样本不能参与内部训练或评估")
        names = ("train", "validation", "test", "external", "blind", "challenge", "overlap")
        assigned: dict[int, str] = {}
        for r, group in zip(rows, groups, strict=True):
            name = r.get("split")
            if name not in names:
                raise ValueError("固定划分时每张图都需要合法的 split")
            if name != "overlap" and assigned.setdefault(int(group), name) != name:
                raise ValueError("同一模板或近重复组跨越不同集合")
        parts = {name: np.flatnonzero([r["split"] == name for r in rows]) for name in names}
        check_parts(y, parts)
        return parts
    stratified = import_module("sklearn.model_selection").StratifiedGroupKFold
    external = np.array([bool(r.get("external")) for r in rows])
    # 外部数据与内部有交集时，保留内部样本，重复的外部组不计分。
    overlap = np.isin(groups, groups[~external]) & external
    pool = np.flatnonzero(~external)
    parts = {"external": np.flatnonzero(external & ~overlap), "overlap": np.flatnonzero(overlap)}
    folds = stratified(n_splits=5, shuffle=True, random_state=42)
    buckets = [pool[test] for _, test in folds.split(pool, y[pool], groups[pool])]
    parts.update(test=buckets[0], validation=buckets[1], train=np.concatenate(buckets[2:]))
    check_parts(y, parts)
    return parts


def check_parts(y, parts):
    for name in ("train", "validation", "test"):
        if len(set(y[parts[name]])) != 2:
            raise ValueError(f"{name} 缺少某一类，请增加独立样本组")


def metrics(y, predicted):
    tp = int(((y == 1) & predicted).sum())
    tn = int(((y == 0) & ~predicted).sum())
    fp = int(((y == 0) & predicted).sum())
    fn = int(((y == 1) & ~predicted).sum())

    def ratio(numerator, denominator):
        return numerator / denominator if denominator else None

    return dict(n=len(y), tp=tp, fp=fp, tn=tn, fn=fn, accuracy=ratio(tp + tn, len(y)),
                precision=ratio(tp, tp + fp), recall=ratio(tp, tp + fn),
                specificity=ratio(tn, tn + fp), f1=ratio(2 * tp, 2 * tp + fp + fn))


def detail_views(path: Path):
    with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as image:
        if image.width * image.height > 25_000_000 or getattr(image, "is_animated", False):
            raise ValueError("局部训练需要不超过 2500 万像素的静态图片")
        with ImageOps.exif_transpose(image) as still:
            width, height = still.size
            edge = max(1, int(min(width, height) * 0.76))
            top = int((height - edge) * 0.28)
            centers = (0.32, 0.5, 0.68) if width / height >= 1.25 else (0.5,)
            for center in centers:
                left = int(center * width - edge / 2)
                tile = still.crop((left, top, left + edge, top + edge)).convert("RGBA")
                data = BytesIO()
                tile.resize((224, 224), Image.Resampling.BILINEAR).save(data, "PNG")
                yield data.getvalue()


def fit_details(rows, encoder_path, x, y, train, validation, min_recall):
    # 先分组，再提取训练局部。每张原图产生的全部视图合计权重为 1。
    np = import_module("numpy")
    logistic = import_module("sklearn.linear_model").LogisticRegression
    encoder = Encoder(encoder_path)
    features, labels, weights = [], [], []
    for i in train:
        if not rows[i].get("detail"):
            continue
        tiles = list(detail_views(Path(rows[i]["path"])))
        features.extend(encoder.encode(tiles))
        labels.extend([y[i]] * len(tiles))
        weights.extend([1 / len(tiles)] * len(tiles))
    if not features:
        raise ValueError("训练集中缺少标记 detail 的样本")
    model = logistic(C=3.0, class_weight="balanced", max_iter=1000, tol=1e-8)
    model.fit(np.concatenate((x[train], features)), np.concatenate((y[train], labels)),
              sample_weight=np.concatenate((np.ones(len(train)), weights)))
    threshold = 0.5
    result = metrics(y[validation], model.predict_proba(x[validation])[:, 1] >= threshold)
    if result["recall"] < min_recall:
        raise ValueError("局部增强模型未达到验证集最低奶蛙召回率")
    return model, threshold, len(features)


def fit(x, y, train, validation, groups, min_recall):
    np = import_module("numpy")
    logistic = import_module("sklearn.linear_model").LogisticRegression
    folds = import_module("sklearn.model_selection").StratifiedGroupKFold
    # 训练集内交叉预测，找出换模板就容易误放的普通奶龙。验证集只用来选参数。
    hard = np.zeros(len(train), dtype=bool)
    if min(len(set(groups[train][y[train] == k])) for k in (0, 1)) >= 4:
        for a, b in folds(4, shuffle=True, random_state=42).split(train, y[train], groups[train]):
            if len(set(y[train[a]])) < 2:
                continue
            probe = logistic(C=100, class_weight="balanced", max_iter=1000)
            probe.fit(x[train[a]], y[train[a]])
            hard[b] = (y[train[b]] == 0) & (probe.predict_proba(x[train[b]])[:, 1] >= 0.25)
    best = None
    for c, weight in product((1.0, 10.0, 100.0), (1, 4) if hard.any() else (1,)):
        model = logistic(C=c, class_weight="balanced", max_iter=1000, tol=1e-8)
        model.fit(x[train], y[train], sample_weight=np.where(hard, weight, 1.0))
        scores = model.predict_proba(x[validation])[:, 1]
        for i in range(1, 100):
            threshold = i / 100
            result = metrics(y[validation], scores >= threshold)
            if result["recall"] < min_recall:
                continue
            key = (result["specificity"], result["recall"], -abs(i - 50), weight, c)
            if best is None or key > best[0]:
                best = key, model, threshold, weight, train[hard]
    if best is None:
        raise ValueError("验证集无法满足最低奶蛙召回率")
    return best[1:]


def train_model(manifest: Path, encoder: Path, output: Path, report: Path, cache: Path,
                min_recall=0.97, details=False):
    if not 0 < min_recall <= 1:
        raise ValueError("最低召回率须大于 0 且不超过 1")
    if (output.suffix != ".json" or encoder.suffix != ".onnx" or
            len({p.resolve() for p in (manifest, encoder, output, report)}) != 4 or
            output.with_suffix(".onnx").resolve() in (report.resolve(), manifest.resolve())):
        raise ValueError("请检查模型扩展名和输入输出路径冲突")
    np = import_module("numpy")
    rows = load_rows(manifest)
    targets = {output.resolve(), output.with_suffix(".onnx").resolve(), report.resolve()}
    if any(Path(row["path"]) in targets for row in rows):
        raise ValueError("输出路径与样本原图冲突")
    x = features(rows, encoder, cache)
    y = np.array([int(r["label"] == "naiwa") for r in rows])
    groups = groups_for(rows, x)
    parts = split(rows, y, groups)
    detail_count = 0
    if details:
        model, threshold, detail_count = fit_details(
            rows, encoder, x, y, parts["train"], parts["validation"], min_recall)
        weight = 1
        hard: list[int] = []
    else:
        model, threshold, weight, hard = fit(x, y, parts["train"], parts["validation"], groups, min_recall)
    for i in hard:
        rows[i]["hard_negative"] = True
    scores = model.predict_proba(x)[:, 1]
    results = {}
    for name, ids in parts.items():
        if name != "overlap" and len(ids):
            results[name] = dict(metrics(y[ids], scores[ids] >= threshold), groups=len(set(groups[ids])))
        for i in ids:
            rows[i].update(split=name, cluster=int(groups[i]), score=float(scores[i]),
                           predicted="naiwa" if scores[i] >= threshold else "nailong")
    spec = dict(format=FORMAT, encoder_sha256=file_hash(encoder), threshold=threshold,
                weights=model.coef_[0].tolist(), intercept=float(model.intercept_[0]))
    output.parent.mkdir(parents=True, exist_ok=True)
    if encoder.resolve() != output.with_suffix(".onnx").resolve():
        shutil.copyfile(encoder, output.with_suffix(".onnx"))
    output.write_text(json.dumps(spec, allow_nan=False), "utf8")
    report.parent.mkdir(parents=True, exist_ok=True)
    summary = dict(threshold=threshold, C=model.C, metrics=results, min_recall=min_recall,
                   hard_negatives=len(hard), hard_weight=weight, training_views=detail_count,
                   counts=dict(Counter(r["split"] for r in rows)), manifest_sha256=file_hash(manifest))
    report.write_text(json.dumps(dict(summary, samples=rows), ensure_ascii=False, indent=2), "utf8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("manifest", "encoder", "output", "report", "cache"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--min-recall", type=float, default=0.97, help="验证集最低奶蛙召回率")
    parser.add_argument("--details", action="store_true", help="用标注 detail 的训练图做局部增强，固定阈值 0.5")
    train_model(**vars(parser.parse_args()))
