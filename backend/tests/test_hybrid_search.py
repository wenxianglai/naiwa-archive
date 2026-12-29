import json
import sys
import time

import pytest

from app.services import hybrid_search
from app.services.finder import Finder
from app.services.hybrid_search import HybridFinder, local_finder


@pytest.fixture
def finder(tmp_path, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "suggest.py").write_text("""
class Suggester:
    def __init__(self, rows):
        self.rows = rows

    def __call__(self, text, limit):
        return self.rows[:limit] if text in ('haol', '好') else []
""", encoding="utf8")
    worker = scripts / "worker.py"
    worker.write_text("""
import json, sys, time
for line in sys.stdin:
    text = json.loads(line)
    if text == "slow":
        time.sleep(10)
    if text == "bad":
        print("invalid", flush=True)
    else:
        print(json.dumps(["b"*64, "b"*64, "invalid"]), flush=True)
""", encoding="utf8")
    monkeypatch.setattr(hybrid_search, "WORKER", worker)
    index = tmp_path / "review/demo.pt"
    index.parent.mkdir()
    rows = [dict(text="好累", sha256=["a" * 64], likely=4)]
    index.with_suffix(".json").write_text(json.dumps(dict(rows=rows, simple={}, emoji={"😫": "好累"})), "utf8")
    engine = HybridFinder(index, sys.executable)
    try:
        yield engine
    finally:
        engine.model.close()


def test_fast_path_does_not_start_worker(finder):
    for prefix in ("ＨＡＯＬ", "好"):
        assert finder.suggest(prefix) == [("好累", ["a" * 64])]
    for query in (None, "", "  ", "123", "１２３"):
        assert finder(query) == []
    assert finder("好累") == finder("😫") == ["a" * 64]
    assert finder.model.process is None


def test_uncached_search_reuses_worker_and_cache_outlives_it(finder):
    assert finder("new") == ["b" * 64]
    child = finder.model.process
    assert finder("another") == ["b" * 64]
    assert finder.model.process is child
    finder.model.close()
    assert child.poll() is not None
    assert child.stdin.closed and child.stdout.closed
    assert finder(" NEW ") == ["b" * 64]
    assert finder.model.process is None


def test_idle_shutdown(finder, monkeypatch):
    monkeypatch.setattr(hybrid_search, "IDLE_SECONDS", 0.1)
    assert finder("new")
    deadline = time.monotonic() + 3
    while finder.model.process and time.monotonic() < deadline:
        time.sleep(0.02)
    assert finder.model.process is None


@pytest.mark.parametrize("query", ["slow", "bad"])
def test_failure_falls_back_without_caching_failure(finder, query, monkeypatch):
    monkeypatch.setattr(hybrid_search, "TIMEOUT", 0.4)
    assert finder(query) == []
    assert finder.model.process is None
    assert finder("unknown") == []
    assert finder("好累") == ["a" * 64]
    assert finder.model.lookup.cache_info().currsize == 0


def test_missing_index_is_optional(tmp_path):
    assert isinstance(local_finder(tmp_path / "missing.pt", sys.executable), Finder)


def test_bad_local_dictionary_is_optional(tmp_path):
    index = tmp_path / "review/search_index.pt"
    index.parent.mkdir()
    rows = [dict(text="好累", sha256=["a" * 64], likely="NaN")]
    index.with_suffix(".json").write_text(json.dumps(dict(rows=rows, simple={}, emoji={})), "utf8")
    assert isinstance(local_finder(index, sys.executable), Finder)


def test_backend_python_home_does_not_interfere_with_worker(finder, monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHONHOME", str(tmp_path))
    assert finder("new") == ["b" * 64]


def test_missing_suggestion_loader_falls_back(tmp_path, monkeypatch):
    index = tmp_path / "review/demo.pt"
    index.parent.mkdir()
    index.with_suffix(".json").write_text(json.dumps(dict(rows=[], simple={}, emoji={})), "utf8")
    monkeypatch.setattr(hybrid_search, "spec_from_file_location", lambda name, path: None)
    assert isinstance(local_finder(index, sys.executable), Finder)
