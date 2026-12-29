import asyncio
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from subprocess import CalledProcessError, run
import sys

from httpx import ASGITransport, AsyncClient
from PIL import Image
import pytest
from sqlalchemy.orm import Session

from app import main
from app.models import ArchiveItem
from app.services.finder import Finder
from app.services.hybrid_search import HybridFinder, configured_finder
from app.services.labels import set_labels
from scripts import search_archive, search_index
from tests.stores import store


@pytest.fixture(autouse=True)
def search_environment(monkeypatch):
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", "")
    monkeypatch.setenv("NAIWA_SEARCH_PYTHON", "")


@pytest.fixture
def archive(tmp_path, monkeypatch):
    root = tmp_path / "storage"
    with store(root) as engine:
        monkeypatch.setattr(search_archive, "database", lambda: engine)
        monkeypatch.setattr(search_archive, "storage_root", lambda: root)
        monkeypatch.setattr(main, "database", lambda: engine)
        monkeypatch.setattr(main, "PROJECT", tmp_path)
        monkeypatch.setenv("NAIWA_SEARCH_URL", "")
        monkeypatch.setenv("NAIWA_SEARCH_MODELS", ".naiwa-search")
        (root / "original").mkdir(parents=True)
        with Session(engine) as db, db.begin():
            for i in range(1, 5):
                item = ArchiveItem(id=i, sha256=sha256(bytes([i])).hexdigest(), media_version="abcd",
                                   file_size=1, width=1, height=1, extension="jpg")
                if i == 1:
                    item.name = "生气奶蛙"
                    set_labels(db, item, ["抱胸"], "表情")
                if i == 3:
                    item.deleted_at = datetime.now(timezone.utc)
                db.add(item)
                (root / item.media_key("original")).write_bytes(bytes([i]))
        yield root, engine


def digest(number):
    return sha256(bytes([number])).hexdigest()


def test_current_files_and_editor_metadata_take_priority(archive):
    root, engine = archive
    extra = {digest(i): {"tag": ["委屈"], "series": "场景"} for i in (1, 2, 3)}
    extra[digest(2)]["sha256"] = digest(3)
    pictures, files = search_archive.read_archive(engine, root, extra)
    assert list(pictures) == ["1-abcd.jpg", "2-abcd.jpg"]
    assert pictures["1-abcd.jpg"]["shows"] == ["生气奶蛙", "抱胸", "表情", "生气"]
    assert pictures["2-abcd.jpg"]["shows"] == ["委屈", "场景"]
    assert pictures["2-abcd.jpg"]["sha256"] == digest(2)
    assert list(files.values()) == [digest(1), digest(2)]


def test_aliases_apply_only_to_matching_series(archive):
    root, engine = archive
    extra = {digest(1): {"series": "躺平时刻"}, digest(2): {"series": "躺平时刻", "also": ["疲惫"]}}
    pictures, _ = search_archive.read_archive(engine, root, extra)
    assert "好累" not in pictures["1-abcd.jpg"]["shows"]
    assert "好累" in pictures["2-abcd.jpg"]["shows"]
    assert {"疲惫", "tired"} <= set(pictures["2-abcd.jpg"]["also"])


def test_rebuild_and_preserve_last_good_index(tmp_path, archive, monkeypatch):
    root, _ = archive
    models = tmp_path / ".naiwa-search"
    for name in ("scripts/search.py", "scripts/suggest.py", "model/search.pt", "model/suggest.pt",
                 "data/search_typed.json", "data/search_pinyin.json", "review/demo.pt"):
        path = models / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"old")
    review = models / "review"
    calls = []

    def run(command, input, **kwargs):
        data = json.loads(input)
        calls.append(data)
        target = Path(command[command.index("--archive-input") + 1])
        target.write_bytes(b"new")
        if len(calls) == 3:
            raise CalledProcessError(1, command)
        target.with_suffix(".cpu").write_bytes(b"compiled")
        target.with_suffix(".json").write_text(json.dumps({"archive": data["archive"]}), "utf8")

    monkeypatch.setattr(search_archive.subprocess, "run", run)
    search_archive.build_archive(models, True, True)
    search_archive.build_archive(models, True, True)
    assert len(calls) == 1
    (review / "search_pictures.json").write_text(json.dumps({digest(2): {"shows": ["捧腹"]}}), "utf8")
    search_archive.build_archive(models, True, True)
    assert len(calls) == 2 and len(calls[-1]["pictures"]) == 2
    (models / "model/suggest.pt").write_bytes(b"new version")
    with pytest.raises(CalledProcessError):
        search_archive.build_archive(models, True, True)
    assert (review / "demo.pt").read_bytes() == b"old"
    assert json.loads((review / "search_index.json").read_bytes())["archive"] == calls[1]["archive"]
    (root / "original/1-abcd.jpg").write_bytes(b"changed")
    with pytest.raises(ValueError, match="摘要"):
        search_archive.build_archive(models, True, True)
    assert len(calls) == 3


def test_manual_index_not_overwritten(tmp_path):
    index = tmp_path / "review/search_index.pt"
    index.parent.mkdir()
    index.write_bytes(b"manual")
    search_archive.build_archive(tmp_path, True, True)
    assert index.read_bytes() == b"manual"


@pytest.mark.parametrize("light", [False, True])
def test_real_index_isolated_from_demo_mock_and_url(tmp_path, archive, monkeypatch, light):
    root, engine = archive
    models = tmp_path / ("models" if light else ".naiwa-search")
    if light:
        monkeypatch.setenv("NAIWA_LIGHT_MODELS", "models")
    else:
        monkeypatch.delenv("NAIWA_SEARCH_MODELS")
    (models / "scripts").mkdir(parents=True)
    (models / "scripts/suggest.py").write_text("""
class Suggester:
    def __init__(self, rows):
        self.rows = rows

    def __call__(self, text, limit):
        return self.rows
""", "utf8")
    review = models / "review"
    review.mkdir()
    prefix = "student_" if light else ""
    for name, word in (("demo", "示例"), ("search_index", "生气")):
        rows = [dict(text=word, sha256=[digest(2), digest(3), digest(1)], likely=5)]
        (review / f"{prefix}{name}.json").write_text(json.dumps(dict(rows=rows, simple={}, emoji={})), "utf8")

    async def check():
        app = main.create_app(root)
        async with app.router.lifespan_context(app):
            assert isinstance(app.state.finder, HybridFinder)
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost/api/v1/") as api:
                assert (await api.get("suggestions?q=s")).json()["data"] == ["生气"]
                page = (await api.get("memes", params={"ask": "生气"})).json()
                assert [row["id"] for row in page["data"]] == [2, 1]
                assert app.state.finder.model.process is None
        demo = main.create_app(root, engine=engine, demo=True)
        async with demo.router.lifespan_context(demo):
            assert demo.state.finder.suggest("s")[0][0] == "示例"
        mock = main.create_app(root, engine=engine)
        async with mock.router.lifespan_context(mock):
            assert isinstance(mock.state.finder, Finder) and not mock.state.finder.url
        injected = main.create_app(root, engine=engine, demo=True)
        custom = injected.state.finder = Finder()
        async with injected.router.lifespan_context(injected):
            assert injected.state.finder is custom
        monkeypatch.setenv("NAIWA_SEARCH_URL", "http://127.0.0.1:8770")
        external = main.create_app(root)
        async with external.router.lifespan_context(external):
            assert external.state.finder.url == "http://127.0.0.1:8770"

    asyncio.run(check())


@pytest.fixture
def student(tmp_path, monkeypatch):
    models = tmp_path / "models"
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", models.name)
    monkeypatch.setenv("NAIWA_DEV_PYTHON", "unused-python")
    for name in ("scripts/student_core.py", "scripts/gallery_check.py", "model/gallery.json",
                 "model/student/search.onnx", "data/search_typed.json", "data/search_pinyin.json"):
        path = models / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"{}")
    (models / "scripts/torch.py").write_text("raise AssertionError('torch')", "utf8")
    (models / "scripts/suggest.py").write_text("class Suggester:\n    def __init__(self, rows): pass", "utf8")
    (models / "scripts/student_search.py").write_text("""
import json
from pathlib import Path
TYPED = Path(__file__).parents[1] / 'data/search_typed.json'
EMOJI = {}

class Searcher:
    simple = {}

    def __init__(self, index):
        self.suggester = self
        if index:
            self.items, self.rows = json.loads(index.read_bytes())

    def add(self, pictures):
        self.items = list(pictures.values())

    def predict(self, pictures, typed):
        self.rows = [dict(text=p['zh'], likely=4, sha256=[p['sha256']]) for p in self.items]

    def save(self, index):
        index.parent.mkdir(exist_ok=True)
        index.write_text(json.dumps([self.items, self.rows]), 'utf8')

    def find(self, text, n):
        return self.items[:n]
""", "utf8")
    return models


def test_light_archive_build_worker_and_export(tmp_path, archive, student, monkeypatch):
    monkeypatch.setattr(search_archive, "PROJECT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["search_index", "--real", "--compile", "--if-changed"])
    search_index.main()
    review = student / "review"
    index = review / "student_search_index.npz"
    metadata = index.with_suffix(".json")
    assert set(review.iterdir()) == {index, metadata}
    before = json.loads(metadata.read_bytes())
    with monkeypatch.context() as patch:
        patch.setenv("NAIWA_SEARCH_PYTHON", "unused-python")
        search_index.main()
    (student / "model/student/search.onnx").write_bytes(b"new version")
    search_index.main()
    assert json.loads(metadata.read_bytes())["archive"] != before["archive"]

    finder = configured_finder(project=tmp_path)
    assert isinstance(finder, HybridFinder)
    try:
        assert finder("生气奶蛙") == finder("词表外的查询") == [digest(1)]
    finally:
        finder.model.close()
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", "")
    run([sys.executable, "-X", "utf8", search_index.__file__, "--models", str(student),
         "--light", "--export", "--compile"], check=True)
    assert json.loads(metadata.read_bytes())["rows"] == before["rows"]
    assert set(review.iterdir()) == {index, metadata}


def test_light_demo_builds_once_without_compilation(tmp_path, student, monkeypatch, capsys):
    demo = tmp_path / "frontend/demo"
    images = tmp_path / "frontend/public/images"
    demo.mkdir(parents=True)
    images.mkdir(parents=True)
    photo = dict(id=1, name="下雨奶蛙", tag=[], series="雨夜")
    (demo / "library.json").write_text(json.dumps({"pictures": [photo]}), "utf8")
    (demo / "search.json").write_text("{}", "utf8")
    Image.new("RGB", (4, 4)).save(images / "naiwa-01.webp")
    monkeypatch.setattr(search_index, "PROJECT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["search_index", "--compile", "--if-changed"])
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    try:
        search_index.main()
        review = student / "review"
        assert {file.name for file in review.iterdir()} == {"student_demo.npz", "student_demo.json"}
        assert json.loads((review / "student_demo.json").read_bytes())["rows"][0]["text"] == "下雨奶蛙"
        capsys.readouterr()
        search_index.main()
        assert capsys.readouterr().out == ""
    finally:
        sys.modules.pop("student_search", None)
