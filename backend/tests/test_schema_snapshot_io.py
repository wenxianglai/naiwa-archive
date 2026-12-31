"""Offline schema snapshot file and JSON handling."""
import json
import os
from stat import S_IMODE
from tempfile import NamedTemporaryFile
from unittest.mock import patch

import pytest

from scripts import schema_audit as audit
from tests.test_schema_audit import sample


@pytest.mark.parametrize("field", ["format", "rls"])
def test_duplicate_json_fields_are_rejected(tmp_path, capsys, field):
    raw = json.dumps(sample().model_dump())
    key = f'"{field}":'
    path = tmp_path / "snapshot.json"
    path.write_text(raw.replace(key, f'{key} "private-value", {key}', 1), encoding="utf-8")
    assert audit.main(["compare", str(path), str(path), "--strict"]) == 1
    assert "private-value" not in capsys.readouterr().err


def test_deeply_nested_json_is_a_format_error(tmp_path):
    path = tmp_path / "nested.json"
    path.write_bytes(b"[" * 2000 + b"]" * 2000)
    assert audit.main(["compare", str(path), str(path)]) == 1


def test_snapshot_limit_counts_utf8_bytes_and_excludes_reports(tmp_path, monkeypatch, capsys):
    snapshot = sample()
    snapshot.objects[0].fields["owner"] = "测试"
    document = snapshot.model_dump()
    payload = (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    path = tmp_path / "snapshot.json"
    monkeypatch.setattr(audit, "MAX_SNAPSHOT_BYTES", len(payload))
    audit.save(path, document)
    assert path.read_bytes() == payload
    assert audit.read_snapshot(path) == snapshot

    monkeypatch.setattr(audit, "MAX_SNAPSHOT_BYTES", len(payload) - 1)
    destination = tmp_path / "too-large.json"
    with patch.object(audit, "database"), patch.object(audit, "capture", return_value=snapshot):
        assert audit.main(["export", str(destination)]) == 1
    assert not destination.exists()
    assert audit.main(["compare", str(path), str(path)]) == 1
    assert capsys.readouterr().err.count("32 MiB") == 2

    monkeypatch.setattr(audit, "MAX_SNAPSHOT_BYTES", 1)
    report = audit.compare(snapshot, snapshot)
    output = tmp_path / "report.json"
    audit.save(output, report)
    assert json.loads(output.read_bytes()) == report


def test_partial_write_is_cleaned_up_and_retry_is_private(tmp_path):
    path = tmp_path / "snapshot.json"
    document = sample().model_dump()

    with NamedTemporaryFile(dir=tmp_path, delete=False) as stream:
        def interrupt(payload):
            stream.file.write(payload[:8])
            raise OSError("disk full")

        with patch.object(audit, "NamedTemporaryFile", return_value=stream), patch.object(stream, "write", interrupt):
            with pytest.raises(OSError, match="disk full"):
                audit.save(path, document)
    assert not list(tmp_path.iterdir())
    audit.save(path, document)
    if os.name == "posix":
        assert S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        audit.save(path, {**document, "objects": []})
    assert json.loads(path.read_bytes()) == document
    assert list(tmp_path.iterdir()) == [path]
