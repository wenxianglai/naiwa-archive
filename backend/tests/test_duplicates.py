from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ArchiveItem, SimilarMeme
from app.services.duplicates import Adapter, Picture, Result, fingerprint, pictures_in, scan
from app.services.ingest import Metadata, _store_approved as ingest
from scripts import duplicates
from tests.stores import store
from tests.test_ingest import sample


# A test process, never selected by the CLI unless explicitly configured by a test.
WORKER = """
import json, os, sys
from pathlib import Path
payload = json.load(sys.stdin)
assert "NAIWA_DB_PASSWORD" not in os.environ
assert "PGPASSWORD" not in os.environ
assert payload["protocol"] == "naiwa.duplicates.v1"
ids = [p["id"] for p in payload["images"]]
for image in payload["images"]:
    assert Path(image["path"]).is_file()
cache = Path(payload["cache_dir"])
(cache / "last.json").write_text(json.dumps(payload))
json.dump(dict(protocol=payload["protocol"], model_version="test-1", processed=ids,
               pairs=[dict(a=ids[1], b=ids[0], score=0.9)]), sys.stdout)
"""


@pytest.fixture()
def library(tmp_path, monkeypatch):
    root = tmp_path / "中文 测试"
    script = tmp_path / "model adapter.py"
    script.write_text(WORKER, encoding="utf-8")
    with store(tmp_path / "db") as engine:
        for width in (60, 70, 80):
            ingest(sample((width, 40)), Metadata(), root, engine)
        monkeypatch.setenv("NAIWA_DB_PASSWORD", "unused")
        monkeypatch.setenv("PGPASSWORD", "unused")
        yield engine, root, tmp_path / "output", Adapter(Path(sys.executable), script, "test-1")


def test_scan_cache_and_invalidation(library):
    engine, root, output, adapter = library
    result, cached = scan(*library)
    assert not cached and result.processed == [1, 2, 3]
    assert result.pairs[0].model_dump() == {"a": 1, "b": 2, "score": 0.9}
    cache = output / "features" / adapter.identity() / "last.json"
    assert not json.loads(cache.read_text())["full"]
    with patch.object(Adapter, "run", side_effect=AssertionError):
        assert scan(*library) == (result, True)
        assert scan(*library, report_only=True) == (result, True)
    assert scan(*library, full=True) == (result, False)
    assert json.loads(cache.read_text())["full"]
    with Session(engine) as db, db.begin():
        db.get_one(ArchiveItem, 2).deleted_at = datetime.now(timezone.utc)
        db.add(SimilarMeme(meme_id=1, similar_id=3, position=0))
    with pytest.raises(ValueError, match="有效报告"):
        scan(*library, report_only=True)
    assert scan(*library)[0].processed == [1, 3]
    assert (root / "original/2.png").exists()
    with Session(engine) as db:
        assert db.scalar(select(SimilarMeme.similar_id)) == 3
    (root / "original/1.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="原图"):
        scan(*library)


@pytest.mark.parametrize("pairs", [
    [{"a": 1, "b": 1, "score": 1}],
    [{"a": 1, "b": 4, "score": 1}],
    [{"a": 1, "b": 2, "score": 1}, {"a": 2, "b": 1, "score": 0.4}],
    [{"a": True, "b": 2, "score": 0.5}],
    [{"a": 1, "b": 2, "score": 1.1}],
    [{"a": 1, "b": 2, "score": float("nan")}],
    [{"a": 1, "b": 2, "score": "0.6"}],
])
def test_invalid_candidates(pairs):
    with pytest.raises(ValidationError):
        Result.model_validate(dict(protocol="naiwa.duplicates.v1", model_version="v1", processed=[1, 2], pairs=pairs))


@pytest.mark.parametrize(("code", "message"), [
    ("print('not JSON')", "格式错误"),
    ("raise SystemExit(3)", "exit code 3"),
    ("import time; time.sleep(8)", "超时"),
    (WORKER.replace("processed=ids", "processed=ids[:2]"), "不完整"),
    (WORKER.replace("test-1", "test-2"), "model_version"),
])
def test_failed_runs_preserve_last_report(library, code, message):
    engine, root, output, adapter = library
    scan(*library)
    previous = (output / "report.json").read_bytes()
    adapter.script.write_text(code, encoding="utf-8")
    with pytest.raises(ValueError, match="有效报告"):
        scan(*library, report_only=True)
    timeout = 1 if message == "超时" else 30
    with pytest.raises(ValueError, match=message):
        scan(engine, root, output, Adapter(adapter.python, adapter.script, adapter.version, timeout))
    assert (output / "report.json").read_bytes() == previous


def test_snapshot_change_during_scan(library):
    engine, root, output, adapter = library
    before = pictures_in(engine, root)
    with patch("app.services.duplicates.pictures_in", side_effect=[before, before[:-1]]):
        with pytest.raises(ValueError, match="扫描期间"):
            scan(*library)
    assert not (output / "report.json").exists()


@pytest.mark.parametrize("options", [{"full": True}, {}, {"report_only": True}])
def test_offline_during_final_hash_rejects_report(library, options):
    engine, root, output, adapter = library
    scan(*library)
    previous = (output / "report.json").read_bytes()
    if options.get("full"):
        ingest(sample((90, 40)), Metadata(), root, engine)
    passes = 0

    def offline_while_hashing(path):
        nonlocal passes
        if path == root / "original/1.png":
            passes += 1
            if passes == (2 if options.get("full") else 1):
                with Session(engine) as db, db.begin():
                    db.get_one(ArchiveItem, 2).deleted_at = datetime.now(timezone.utc)
        return fingerprint(path)

    with patch("app.services.duplicates.fingerprint", offline_while_hashing):
        with pytest.raises(ValueError, match="扫描期间"):
            scan(*library, **options)
    assert (output / "report.json").read_bytes() == previous


def test_timeout_with_large_unread_input(tmp_path):
    script = tmp_path / "unresponsive.py"
    script.write_text("import time, pathlib\ntime.sleep(4)\npathlib.Path('finished').touch()\n", encoding="utf-8")
    adapter = Adapter(Path(sys.executable), script, "test-1", timeout=1)
    pictures = [Picture(id=i, sha256="a" * 64, path=f"{i}.png") for i in range(2000)]
    with pytest.raises(ValueError, match="超时"):
        adapter.run(pictures, tmp_path, full=True)
    assert not (tmp_path / "finished").exists()


def test_empty_or_singleton_skips_model(library):
    engine, root, output, adapter = library
    with Session(engine) as db, db.begin():
        for item_id in (2, 3):
            db.get_one(ArchiveItem, item_id).deleted_at = datetime.now(timezone.utc)
    with patch.object(Adapter, "run", side_effect=AssertionError):
        result, _ = scan(*library)
        assert not result.pairs and result.processed == [1]


def test_cli_example_isolated(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["duplicates", "check", "--example"])
    with patch.object(duplicates, "database", side_effect=AssertionError):
        assert duplicates.main() == 0
    assert "示例协议检查通过" in capsys.readouterr().out
    monkeypatch.setenv("NAIWA_DUPLICATE_SCRIPT", "")
    with pytest.raises(ValueError, match="NAIWA_DUPLICATE_SCRIPT"):
        duplicates.configured_adapter(False)
