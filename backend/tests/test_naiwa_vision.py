import json
from io import BytesIO
from unittest.mock import patch

import pytest
from PIL import Image

from scripts import naiwa_vision as vision
from scripts import train_naiwa_vision as training


def test_model_validation_before_opening_encoder(tmp_path):
    path = tmp_path / "classifier.json"
    encoder = path.with_suffix(".onnx")
    encoder.write_bytes(b"test")
    spec = dict(format=vision.FORMAT, threshold=0.5, intercept=0.0,
                weights=[0.0] * vision.DIMENSION, encoder_sha256=vision.file_hash(encoder))
    with patch.object(vision, "Encoder") as load:
        for change in (dict(encoder_sha256="bad"), dict(format="bad"), dict(weights=[1]),
                       dict(threshold=0), dict(intercept=float("nan")), dict(threshold=True)):
            path.write_text(json.dumps({**spec, **change}), "utf8")
            with pytest.raises(ValueError):
                vision.load_filter(path)
        load.assert_not_called()
        path.write_text(json.dumps(spec), "utf8")
        assert vision.load_filter(path).threshold == 0.5
        load.assert_called_once_with(encoder)


def test_manifest_rejects_conflicts_and_changed_files(tmp_path):
    path = tmp_path / "samples.json"
    (tmp_path / "one.jpg").write_bytes(b"test")
    one = dict(path="one.jpg", label="naiwa", split="train")
    for change in (dict(label="nailong"), dict(split="test"), dict(sha256="bad"),
                   dict(detail="false"), dict(detail=True)):
        path.write_text(json.dumps([one, {**one, **change}]), "utf8")
        with pytest.raises(ValueError):
            training.load_rows(path)
    path.write_text(json.dumps([one, one, {"label": "exclude"}]), "utf8")
    assert len(training.load_rows(path)) == 1


def test_group_and_split_leakage():
    np = pytest.importorskip("numpy")
    rows = [dict(group="a", split="train"), dict(group="a", split="train"),
            dict(group="b", split="test"), dict(group="c", split="test")]
    groups = training.groups_for(rows, np.array([[1., 0], [0, 1.], [0, 1.], [-1., 0]]))
    assert groups[0] == groups[2] != groups[3]
    with pytest.raises(ValueError, match="近重复"):
        training.split(rows, np.array([0, 1, 0, 1]), groups)
    with pytest.raises(ValueError, match="外部样本"):
        training.split([dict(rows[0], external=True), *rows[1:]], np.array([0, 1, 0, 1]), groups)


def test_training_does_not_overwrite_inputs(tmp_path):
    manifest = tmp_path / "samples.json"
    encoder = tmp_path / "model.onnx"
    for output, report in [(encoder, manifest), (tmp_path / "head.json", manifest)]:
        with pytest.raises(ValueError, match="路径冲突"):
            training.train_model(manifest, encoder, output, report, tmp_path)


def test_fit_uses_training_and_validation_only():
    np = pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    y = np.arange(40) % 2
    x = np.stack((1 - y, y), axis=1).astype(float)
    x[0] = x[1]
    indices = np.arange(len(x))
    a = training.fit(x, y, indices[:20], indices[20:30], indices, 0.97)
    y[30:] = 1 - y[30:]
    x[30:] *= -50
    b = training.fit(x, y, indices[:20], indices[20:30], indices, 0.97)
    np.testing.assert_allclose(a[0].coef_, b[0].coef_)
    assert a[1:3] == b[1:3]
    assert 0 in a[3] and all(i < 20 and not y[i] for i in a[3])
    metrics = training.metrics(y[:4], np.array([False, True, True, True]))
    assert metrics["specificity"] == 0.5 and metrics["recall"] == 1
    assert metrics["precision"] == 2 / 3 and metrics["accuracy"] == 0.75


@pytest.mark.parametrize("size,count", [((200, 100), 3), ((100, 200), 1)])
def test_detail_views(tmp_path, size, count):
    path = tmp_path / "image.png"
    Image.new("RGB", size, "white").save(path)
    tiles = list(training.detail_views(path))
    assert len(tiles) == count
    for data in tiles:
        with Image.open(BytesIO(data)) as tile:
            assert tile.format == "PNG" and tile.size == (224, 224)


def test_details_only_crop_training_images_and_check_recall(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    path = tmp_path / "train.png"
    Image.new("RGB", (200, 100), "white").save(path)
    y = np.arange(30) % 2
    x = np.stack((1 - y, y), axis=1).astype(float)
    rows = [dict(path=path if i == 0 else tmp_path / "unavailable.png", detail=i == 0 or i >= 20)
            for i in range(len(y))]
    train, validation = np.arange(20), np.arange(20, 26)
    with patch.object(training, "Encoder") as encoder:
        encode = encoder.return_value.encode
        encode.return_value = np.repeat(x[:1], 3, axis=0)
        args = rows, path, x, y, train, validation, 0.97
        _, threshold, count = training.fit_details(*args)
        encode.assert_called_once()
        assert threshold == 0.5 and count == 3
        x[validation] = x[0]
        with pytest.raises(ValueError, match="召回率"):
            training.fit_details(*args)
        rows[0]["detail"] = False
        with pytest.raises(ValueError, match="缺少标记"):
            training.fit_details(*args)
