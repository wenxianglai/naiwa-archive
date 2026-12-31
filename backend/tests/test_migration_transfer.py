"""Exercise encrypted handoff with disposable keys and no network."""
from hashlib import sha256
from io import BytesIO
import json
import os
from types import SimpleNamespace

from cryptography.fernet import Fernet
import pytest

from app.services.ingest import ingest, Metadata
from scripts import migration_transfer as tool
from scripts.migration_package import package
from tests.test_ingest import sample
from tests.test_migration_package import gallery as gallery

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX private staging")


@pytest.fixture()
def batch(gallery, tmp_path):
    engine, root, out = gallery
    ingest(sample((90, 47)), Metadata(name="临时样本"), root, engine)
    path, _ = package(engine, root, "local", out)
    folders = [tmp_path / x for x in ("sealed", "keys", "received")]
    for folder in folders:
        folder.mkdir(mode=0o700)
    return path, sha256(path.read_bytes()).hexdigest(), *folders


def test_verified_round_trip(batch, monkeypatch, capsys):
    source, digest, out, keys, dest = batch
    result = tool.transfer("seal", source, out, digest, keys)
    token = out / result["file"]
    key = next(keys.iterdir()).read_bytes()
    args = ["open", str(token), "--output", str(dest), "--sha256", digest]

    def receive(data):
        monkeypatch.setattr(tool.sys, "stdin", SimpleNamespace(isatty=lambda: False, buffer=BytesIO(data)))
        return tool.main(args)

    assert receive(Fernet.generate_key()) == 2
    assert not list(dest.iterdir())
    assert receive(key) == 0
    restored = next(dest.iterdir())
    assert restored.read_bytes() == source.read_bytes()
    assert receive(key) == 2
    for file in (token, restored, *keys.iterdir()):
        assert file.stat().st_mode & 0o777 == 0o600
    logs = capsys.readouterr()
    assert key.decode() not in logs.out + logs.err
    assert json.loads(logs.out)["count"] == 1


def test_reject_bad_digest_shared_dirs_and_tampering(batch, monkeypatch):
    source, digest, out, keys, dest = batch
    for expected, folder in (("0" * 64, keys), (digest, out)):
        with pytest.raises(ValueError):
            tool.transfer("seal", source, out, expected, folder)
    assert not list(out.iterdir()) and not list(keys.iterdir())
    tool.transfer("seal", source, out, digest, keys)
    token = next(out.iterdir())
    key = next(keys.iterdir()).read_bytes()
    token.write_bytes(token.read_bytes()[:-18])
    monkeypatch.setattr(tool.sys, "stdin", SimpleNamespace(isatty=lambda: False, buffer=BytesIO(key)))
    assert tool.main(["open", str(token), "--output", str(dest), "--sha256", digest]) == 2
    assert not list(dest.iterdir())


def test_refuse_history_and_public_output(gallery, tmp_path):
    engine, root, out = gallery
    ingest(sample((90, 47)), Metadata(), root, engine, previous=sample((10, 22)))
    file, _ = package(engine, root, "local", out)
    with pytest.raises(ValueError, match="历史"):
        tool.verify(file.read_bytes(), sha256(file.read_bytes()).hexdigest())
    dest = tmp_path / "public"
    dest.mkdir()
    dest.chmod(0o755)
    with pytest.raises(ValueError, match="0700"):
        tool.publish(dest / "copy", b"data")
