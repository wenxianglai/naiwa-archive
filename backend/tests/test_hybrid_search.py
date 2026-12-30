import asyncio
from hashlib import sha256
import json
import sys
import time

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import fixture_database
from app.main import create_app
from app.models import Base
from app.services.images import placeholder
from app.services import hybrid_search
from app.services.finder import Finder
from app.services.hybrid_search import HybridFinder, local_finder
from app.services.ingest import Metadata, ingest


@pytest.fixture
def demo_index(tmp_path, monkeypatch):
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
    monkeypatch.setenv("NAIWA_SEARCH_URL", "")
    monkeypatch.setenv("NAIWA_SEARCH_MODELS", str(tmp_path))
    monkeypatch.setenv("NAIWA_SEARCH_PYTHON", sys.executable)
    return index


@pytest.fixture
def finder(demo_index):
    engine = HybridFinder(demo_index, sys.executable)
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


def test_demo_api_suggests_then_searches_and_closes_worker(demo_index, tmp_path):
    root = tmp_path / "library"
    engine = fixture_database(root)
    Base.metadata.create_all(engine)
    raw = placeholder(1, "original")[0]
    picture = ingest(raw, Metadata(name="窗外"), root, engine)
    data = demo_index.with_suffix(".json")
    index = json.loads(data.read_text("utf8"))
    index["rows"][0]["sha256"] = [sha256(raw).hexdigest()]
    data.write_text(json.dumps(index), "utf8")

    app = create_app(root, engine=engine, demo=True)

    async def check_api():
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost/api/v1/",
        ) as client:
            async def get(path, **params):
                response = await client.get(path, params=params)
                response.raise_for_status()
                return response.json()

            model = app.state.finder.model
            assert (await get("suggestions", q="haol"))["data"] == ["好累"]
            assert (await get("memes", q="好累"))["total"] == 0
            found = (await get("memes", ask="好累"))["data"]
            assert [row["id"] for row in found] == [picture.id]
            assert model.process is None
            assert (await get("memes", ask="词表外", q="窗外"))["total"] == 1
            child = model.process
            assert child is not None and child.poll() is None
        assert child.poll() is not None

    asyncio.run(check_api())


def test_demo_index_is_isolated_and_http_takes_priority(demo_index, tmp_path, monkeypatch):
    # 只检查配置，不启动正式数据库。
    assert isinstance(create_app().state.finder, Finder)
    engine = fixture_database(tmp_path / "fixture")
    try:
        assert isinstance(create_app(engine=engine).state.finder, Finder)
        demo_index.with_suffix(".json").rename(demo_index.with_name("search_index.json"))
        assert isinstance(create_app().state.finder, HybridFinder)
        assert isinstance(create_app(engine=engine, demo=True).state.finder, Finder)
        monkeypatch.setenv("NAIWA_SEARCH_URL", "http://127.0.0.1:8770")
        assert create_app().state.finder.url == "http://127.0.0.1:8770"
    finally:
        engine.dispose()
