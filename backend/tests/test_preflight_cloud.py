"""Offline fixtures following deploy/cloud/admin/cloud_backup.py's event format."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.models import ArchiveItem
from scripts import migration_preflight as preflight, preflight_cloud as cloud


@pytest.fixture
def remote():
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    events = [
        dict(event="backup_start", location="remote"),
        dict(event="snapshot", location="remote", snapshot="a" * 64),
        dict(event="checked", location="remote", snapshot="a" * 64),
        dict(event="restore_verified", location="remote", original="a" * 64, snapshot="b" * 64),
        dict(event="backup_complete"),
    ]
    return [dict(event, time=(start + timedelta(seconds=i)).isoformat()) for i, event in enumerate(events)]


def status(tmp_path, events):
    path = tmp_path / "events.jsonl"
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    return cloud.backup_status(path, datetime.now(timezone.utc))


@pytest.mark.parametrize("last", [
    dict(event="collection_start"), dict(event="command_error", program="pg_dump"), dict(event="dump"),
])
def test_collection_failure_supersedes_previous_success(tmp_path, remote, last):
    # The next attempt can fail before it ever reaches staged or backup_start.
    failed = [*remote, dict(last, time=datetime.now(timezone.utc).isoformat())]
    with pytest.raises(ValueError):
        status(tmp_path, failed)


def test_remote_can_follow_a_previous_failure_and_local_snapshot(tmp_path, remote):
    start = remote[0]["time"]
    previous = dict(event="snapshot_failed", time=start, location="remote")
    local = [dict(event, location="local", time=start) for event in remote[:-1]]
    assert status(tmp_path, [previous, *local, *remote]) == {
        "snapshot": "b" * 64, "verifiedAt": remote[3]["time"],
    }


@pytest.mark.parametrize(("index", "changes"), [
    (1, dict(snapshot="c" * 64)),
    (1, dict(location="local")),
    (2, dict(time="2020-01-01T00:00:00Z")),
    (2, dict(time="2020-01-01T00:00:00")),
    (3, dict(snapshot="a" * 64)),
    (4, dict(time="9999-01-01T00:00:00Z")),
])
def test_contradictory_run_is_blocked(tmp_path, remote, index, changes):
    remote[index].update(changes)
    with pytest.raises(ValueError):
        status(tmp_path, remote)


def test_missing_snapshot_or_duplicate_check_is_blocked(tmp_path, remote):
    with pytest.raises(ValueError):
        status(tmp_path, [remote[0], *remote[2:]])
    with pytest.raises(ValueError):
        status(tmp_path, [*remote[:-1], dict(remote[2], snapshot="c" * 64, time=remote[-1]["time"]), remote[-1]])


def test_restore_must_follow_snapshot_verification(tmp_path, monkeypatch, remote):
    for name in ("RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID", "DB_REF"):
        monkeypatch.setenv(name, "fixture")
    verified = remote[3]
    proof = tmp_path / "drill.json"
    proof.write_text(json.dumps(dict(
        format="naiwa.restore-drill.v1", project="fixture", environment="fixture", dbRef="fixture",
        snapshot=verified["snapshot"], completedAt=verified["time"], database=True, media=True, inbox=True, avatars=True,
    )), encoding="utf-8")
    assert not cloud.restore_evidence(proof, verified["snapshot"], verified["time"])


@pytest.mark.parametrize("missing", [False, True])
def test_failed_preview_blocks_r2_and_redacts_provider_error(tmp_path, monkeypatch, missing):
    raw = b"fixture"
    row = ArchiveItem(id=1, width=400, height=300, extension="png", sha256=sha256(raw).hexdigest())
    client = Mock(spec=["get_object", "head_object", "close"])
    client.get_object.return_value = {"Body": BytesIO(raw)}
    if missing:
        client.head_object.side_effect = RuntimeError("private-provider-error")
    else:
        client.head_object.return_value = {"ContentLength": 0}
    module = SimpleNamespace(client=lambda *a, **kw: client, Config=lambda **kw: None)
    monkeypatch.setattr(cloud, "import_module", lambda name: module)
    for key in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
        monkeypatch.setenv(key, "a" * 32)
    report = preflight.Report(True)
    preflight.inspect_cloud(tmp_path, [row], None, report)
    result = next(check for check in report.checks if check["check"] == "r2_sample")
    assert result["status"] == "BLOCKED" and result["keysRead"] == 0
    assert "private-provider-error" not in json.dumps(report.result())
    client.head_object.assert_called_once_with(Bucket="a" * 32, Key=row.r2_key("320"))
    client.close.assert_called_once_with()


def test_release_marker_agrees_with_platform_or_blocks(monkeypatch):
    marker = Mock()
    marker.stat.return_value = SimpleNamespace(st_uid=0, st_mode=0o444, st_size=41)
    marker.read_bytes.return_value = b"a" * 40 + b"\n"
    monkeypatch.setattr(cloud, "RELEASE_COMMIT", marker)
    monkeypatch.setattr(cloud.os.path, "lexists", lambda path: path is marker)
    monkeypatch.setattr(cloud, "check_root", lambda *a, **kw: None)
    monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA", raising=False)
    assert cloud.deployed_commit() == "a" * 40
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "a" * 40)
    assert cloud.deployed_commit() == "a" * 40
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "b" * 40)
    with pytest.raises(ValueError):
        cloud.deployed_commit()
    monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA")
    for owner, mode, value in [(1, 0o444, b"a"), (0, 0o644, b"a"), (0, 0o444, b"X")]:
        marker.stat.return_value = SimpleNamespace(st_uid=owner, st_mode=mode, st_size=41)
        marker.read_bytes.return_value = value * 40 + b"\n"
        with pytest.raises(ValueError):
            cloud.deployed_commit()
