import json
from hashlib import sha256
from importlib import import_module

import pytest

from admin import review_head

np = pytest.importorskip("numpy")
trainer = import_module("scripts.train_review_head")


@pytest.fixture
def samples():
    # 每折一组，每组含两个类别。正交特征对未见组没有预测力。
    return dict(x=np.eye(10, 768, dtype=np.float32), y=np.array([0, 1] * 5),
                groups=np.array([11, 11, 6, 6, 3, 3, 0, 0, 1, 1]), detector=np.array([0, 1] * 5))


def test_train_reproducible_and_loadable(tmp_path, samples, monkeypatch, capsys):
    data = tmp_path / "samples.npz"
    np.savez(data, **samples)
    encoder = tmp_path / "encoder.onnx"
    encoder.write_bytes(b"encoder")
    output = tmp_path / "result"
    args = [str(data), str(output), "--encoder", str(encoder), "--detector-version", "test"]
    trainer.main(args)
    spec = json.loads((output / "review.json").read_text(encoding="utf-8"))
    weights = (output / "review.npz").read_bytes()
    assert json.loads(capsys.readouterr().out) == spec == {
        "format": "naiwa-review-svm-v1", "encoder_sha256": sha256(b"encoder").hexdigest(),
        "detector_version": "test", "weights_sha256": sha256(weights).hexdigest(),
        "low": 0.0, "high": 0.5, "detector_weight": 1.5,
    }
    assert trainer.train(data, tmp_path / "repeat", encoder, "test") == spec
    with pytest.raises(FileExistsError):
        trainer.train(data, output, encoder, "test")
    assert (output / "review.npz").read_bytes() == weights

    (output / "naiwa-vision.onnx").write_bytes(encoder.read_bytes())
    monkeypatch.setattr(review_head, "Encoder", lambda path: None)
    head = review_head.ReviewHead(output)
    scores = head.score(samples["x"], np.full(10, 0.5))
    assert scores == pytest.approx(samples["y"] * 2 - 1, abs=1e-4)


def test_calibration_uses_unseen_groups_and_keeps_positive_margin(samples):
    scores = trainer._out_of_fold(samples["x"].astype(float), samples["y"].astype(float), samples["groups"])
    assert scores == pytest.approx(np.zeros(10), abs=1e-4)
    weight, low = trainer._calibrate(np.array([-0.2, -0.22, -0.209]), np.array([1, 0, 0]), np.full(3, 0.5))
    assert weight == 0.0
    assert low == pytest.approx(-0.21)


@pytest.mark.parametrize("field,value", [
    ("x", np.eye(10, 767)), ("x", np.zeros((10, 768))), ("x", np.eye(10, 768) * np.nan),
    ("x", np.array([{}], dtype=object)), ("y", np.zeros((10, 1))), ("y", np.full(10, 2)),
    ("y", np.zeros(10)), ("groups", np.zeros(10)), ("groups", np.zeros(10, dtype=int)),
    ("groups", np.arange(9)), ("detector", None), ("detector", np.full(10, np.inf)),
    ("detector", np.full(10, -0.01)), ("detector", np.full(10, 1.01)), ("detector", np.zeros(9)),
])
def test_invalid_data_produces_no_model(tmp_path, samples, field, value):
    if value is None:
        del samples[field]
    else:
        samples[field] = value
    data = tmp_path / "samples.npz"
    np.savez(data, **samples)
    encoder = tmp_path / "encoder.onnx"
    encoder.write_bytes(b"encoder")
    output = tmp_path / "result"
    with pytest.raises(ValueError):
        trainer.train(data, output, encoder, "test")
    assert not output.exists()


def test_duplicate_vectors_cannot_cross_groups(tmp_path, samples):
    samples["x"][2] = samples["x"][0]
    samples["x"][2, 1] = -0.0
    path = tmp_path / "samples.npz"
    np.savez(path, **samples)
    with pytest.raises(ValueError, match="分组"):
        trainer._load(path)
