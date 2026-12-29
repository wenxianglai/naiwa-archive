"""联合识别只提供审核建议，保留检测器结论以便查错。"""
from hashlib import sha256
import json
from time import monotonic
from unittest.mock import Mock

import pytest

from admin.analysis import Analyzer
from scripts.ask_model import MODELS


@pytest.fixture
def profile(tmp_path, monkeypatch):
    crawl = tmp_path / "crawl"
    crawl.mkdir()
    (crawl / "review.json").write_bytes(b"fixture")
    path = tmp_path / "test.png"
    path.write_bytes(b"test")
    head = Mock()
    monkeypatch.setattr("admin.analysis.ReviewHead", head)
    return Analyzer(tmp_path, tmp_path), path, head


@pytest.mark.parametrize("detected,combined,expected", [
    ("yes", "yes", "yes"), ("no", "yes", "unsure"),
    ("yes", "no", "no"), ("no", "unsure", "unsure"),
])
def test_review_keeps_metadata(profile, detected, combined, expected):
    analyzer, path, head = profile
    head.return_value.classify.return_value = (combined, 0.9)
    row = dict(digest=sha256(b"test").hexdigest(), score=0.8, model="v1",
               answer=detected, tag=["大笑"], series="奶蛙", copy_of="other")
    analyzer._cross_check(row, path)
    head.return_value.classify.assert_called_once_with(b"test", 0.8, "v1")
    assert row["answer"] == expected and row["review_answer"] == detected
    assert row["review_version"] == sha256(b"fixture").hexdigest()
    assert (row["tag"], row["series"], row["copy_of"]) == (["大笑"], "奶蛙", "other")


def test_corrupt_profile_or_changed_image_never_returns_no(profile):
    analyzer, path, head = profile
    head.side_effect = ValueError("文件损坏")
    row = dict(digest=sha256(b"test").hexdigest(), score=0, model="v1", answer="no")
    for _ in range(2):
        current = row.copy()
        analyzer._cross_check(current, path)
        assert current["answer"] == "unsure" and "review_version" not in current
        head.side_effect = None
        path.write_bytes(b"new")
    head.return_value.classify.assert_not_called()


@pytest.fixture
def installed(profile):
    analyzer, path, _ = profile
    analyzer.models = path.parent
    (analyzer.models / "model").mkdir()
    for filename in MODELS:
        (analyzer.models / "model" / filename).touch()
    return profile


def test_background_cannot_interrupt_foreground(installed):
    analyzer, path, _ = installed
    analyzer.queue["active"] = path
    assert analyzer.request("new", path, background=True) == {"status": "pending"}
    assert list(analyzer.queue) == ["active"] and analyzer.worker is None


@pytest.mark.parametrize("previous", [b"fixture", None])
def test_cache_tracks_model_replacement_or_installation(installed, previous):
    analyzer, path, _ = installed
    spec = analyzer.root / "crawl/review.json"
    row = dict(digest="test", answer="yes")
    if previous is None:
        spec.unlink()
    else:
        row["review_version"] = sha256(previous).hexdigest()
    result = dict(status="ready", row=row)
    analyzer.results["test"] = (monotonic() + 10, result)
    assert analyzer.request("test", path) == result
    spec.write_bytes(b"changed")
    analyzer.worker = Mock()
    assert analyzer.request("test", path) == {"status": "pending"}
    assert "test" not in analyzer.results and analyzer.queue == {"test": path}


def test_failed_cross_check_cannot_cache_detector_yes(installed):
    analyzer, path, head = installed
    head.side_effect = ValueError("文件损坏")
    digest = sha256(path.read_bytes()).hexdigest()
    child = analyzer.process = Mock()
    child.poll.return_value = None
    child.stdout.readline.return_value = json.dumps(dict(digest=digest, score=1, model="v1", answer="yes"))
    assert analyzer._ask(digest, path)["status"] == "unavailable"


def test_unreadable_profile_disallows_cached_and_fresh_yes(installed):
    analyzer, path, _ = installed
    spec = analyzer.root / "crawl/review.json"
    spec.unlink()
    spec.mkdir()
    row = dict(digest="test", answer="yes", review_version=sha256(b"fixture").hexdigest())
    analyzer.results["test"] = (monotonic() + 10, dict(status="ready", row=row))
    assert analyzer.request("test", path)["status"] == "unavailable"
    assert "test" not in analyzer.results
    assert not analyzer._cross_check(row, path)
    assert row["answer"] == "unsure" and "review_version" not in row


def test_model_replaced_during_classification_discards_yes(profile):
    analyzer, path, head = profile

    def changed(*args):
        (analyzer.root / "crawl/review.json").write_bytes(b"changed")
        return "yes", 0.99

    head.return_value.classify.side_effect = changed
    row = dict(digest=sha256(path.read_bytes()).hexdigest(), answer="yes", score=1, model="v1")
    assert not analyzer._cross_check(row, path)
    assert row["answer"] == "unsure" and "review_version" not in row
