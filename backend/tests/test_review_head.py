import json
import math

import pytest

from admin import review_head
from scripts.naiwa_vision import DIMENSION, file_hash

np = pytest.importorskip("numpy")


@pytest.fixture
def crawl(tmp_path, monkeypatch):
    encoder = tmp_path / "naiwa-vision.onnx"
    encoder.write_bytes(b"encoder")
    vectors = np.eye(2, DIMENSION)

    class FakeEncoder:
        def __init__(self, path):
            assert path == encoder

        def encode(self, images):
            if images != [b"image"]:
                raise OSError("图片已损坏")
            return vectors[:1]

    monkeypatch.setattr(review_head, "Encoder", FakeEncoder)
    weights = tmp_path / "review.npz"
    np.savez(weights, support=vectors, coef=[0.5, 0.0], bias=-0.5)
    spec = dict(format="naiwa-review-svm-v1", detector_version="0b158d0afe04",
                encoder_sha256=file_hash(encoder), weights_sha256=file_hash(weights),
                low=-0.25, high=0.25, detector_weight=1.0)
    (tmp_path / "review.json").write_text(json.dumps(spec), encoding="utf-8")
    return tmp_path


def change_spec(crawl, **changes):
    path = crawl / "review.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**spec, **changes}), encoding="utf-8")


def test_decision_boundaries(crawl):
    head = review_head.ReviewHead(crawl)
    for score, answer in [(0, "no"), (0.25, "unsure"), (0.5, "unsure"), (0.75, "yes"), (1, "yes")]:
        assert head.classify(b"image", score, "0b158d0afe04") == (answer, score - 0.5)


def test_batch_kernel_and_detector(crawl):
    head = review_head.ReviewHead(crawl)
    vectors = np.eye(2, DIMENSION)[[1] * 512 + [0]]
    result = head.score(vectors, [0.75] * 512 + [0])
    assert result.shape == (513,)
    assert result[:-1] == pytest.approx([0.5 * math.exp(-2) - 0.25] * 512)
    assert result[-1] == pytest.approx(-0.5)


@pytest.mark.parametrize("raw", [b"", b"broken", None])
def test_invalid_image(crawl, raw):
    with pytest.raises(ValueError):
        review_head.ReviewHead(crawl).classify(raw, 0.5, "0b158d0afe04")


@pytest.mark.parametrize("score", [None, True, "0.3", -0.01, 1.01, math.nan, math.inf])
def test_invalid_detector_score(crawl, score):
    with pytest.raises(ValueError):
        review_head.ReviewHead(crawl).classify(b"image", score, "0b158d0afe04")


def test_invalid_detector_version_and_features(crawl):
    head = review_head.ReviewHead(crawl)
    with pytest.raises(ValueError, match="版本"):
        head.classify(b"image", 0.5, "other")
    for vectors in (np.zeros((1, DIMENSION)), np.eye(1, 2), np.eye(1, DIMENSION) * math.nan):
        with pytest.raises(ValueError):
            head.score(vectors, [0.5])
    with pytest.raises(ValueError):
        head.score(np.eye(2, DIMENSION), [0.5])


@pytest.mark.parametrize("changes", [
    {"format": "unknown"}, {"detector_version": ""}, {"low": 0.25}, {"high": math.nan},
    {"detector_weight": math.inf}, {"low": False}, {"encoder_sha256": "bad"}, {"weights_sha256": "bad"},
])
def test_invalid_spec(crawl, changes):
    change_spec(crawl, **changes)
    with pytest.raises(ValueError):
        review_head.ReviewHead(crawl)


@pytest.mark.parametrize("changes", [
    {"support": np.eye(2, 3)}, {"support": np.zeros((2, DIMENSION))}, {"coef": [1]},
    {"coef": [1, math.inf]}, {"bias": [0]}, {"bias": math.nan}, {"bias": np.array({}, dtype=object)},
])
def test_invalid_weights(crawl, changes):
    path = crawl / "review.npz"
    with np.load(path, allow_pickle=False) as original:
        data = {**original, **changes}
    np.savez(path, **data)
    change_spec(crawl, weights_sha256=file_hash(path))
    with pytest.raises(ValueError):
        review_head.ReviewHead(crawl)


def test_corrupt_archive(crawl):
    path = crawl / "review.npz"
    path.write_bytes(b"not npz")
    change_spec(crawl, weights_sha256=file_hash(path))
    with pytest.raises(ValueError):
        review_head.ReviewHead(crawl)
