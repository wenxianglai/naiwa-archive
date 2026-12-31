"""Offline cloud probes and an isolated read-only PostgreSQL rehearsal."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import PureWindowsPath
from types import SimpleNamespace

import pytest
from sqlalchemy import event

from app.models import ArchiveItem
from app.services.ingest import ingest, Metadata
from scripts import migration_preflight as preflight, preflight_cloud as cloud
from scripts.migration_package import package
from tests.stores import store
from tests.test_ingest import sample


def test_explicit_target_required(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(cloud, "create_engine", lambda *a, **kw: pytest.fail("unexpected connection"))
    for args in ([], ["--production"], ["--sandbox", str(tmp_path), "--production"],
                 ["--sandbox", str(tmp_path), "--bucket", "not-local"]):
        with pytest.raises(SystemExit):
            preflight.main(args)
    monkeypatch.setenv("NAIWA_PRODUCTION", "0")
    monkeypatch.setenv("NAIWA_ADMIN_PASSWORD", "never-in-output")
    assert preflight.main(["--production", "--project", "test", "--environment", "example",
                           "--db-ref", "ref", "--bucket", "test", "--commit", "a" * 40]) == 2
    out = capsys.readouterr().out
    assert json.loads(out)["status"] == "BLOCKED" and "never-in-output" not in out


@pytest.mark.parametrize("windows", [False, True])
def test_production_requires_matching_identity(monkeypatch, windows):
    if windows:
        monkeypatch.setattr(cloud, "GALLERY", PureWindowsPath("/data/gallery"))
    env = dict(RAILWAY_PROJECT_ID="p", RAILWAY_ENVIRONMENT_ID="e", RAILWAY_ENVIRONMENT_NAME="production",
               RAILWAY_SERVICE_NAME="admin", RAILWAY_GIT_COMMIT_SHA="a" * 40, NAIWA_PRODUCTION="1",
               DB_REF="ref", R2_BUCKET="bucket", NAIWA_STORAGE="/data/gallery", NAIWA_DB_NAME="postgres",
               NAIWA_DB_HOST="test.pooler.supabase.com", NAIWA_DB_PORT="5432", NAIWA_DB_SSLMODE="verify-full",
               NAIWA_DB_SSLROOTCERT=cloud.CA, NAIWA_ADMIN_PASSWORD="fixture")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    for key in ("PGHOSTADDR", "PGOPTIONS", "PGSERVICE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(cloud, "check_root", lambda *a, **kw: None)
    args = ("p", "e", "ref", "bucket", "a" * 40)
    # SQLAlchemy creates the engine lazily. No sockets are opened.
    engine = cloud.production_engine(*args)
    try:
        assert engine.url.username == "naiwa_admin.ref" and engine.url.query["sslmode"] == "verify-full"
        assert engine.get_execution_options()["postgresql_readonly"]
    finally:
        engine.dispose()
    for key in (*env, "PGHOSTADDR", "PGSERVICE", "PGOPTIONS"):
        with monkeypatch.context() as patch:
            patch.setenv(key, "" if key == "NAIWA_ADMIN_PASSWORD" else "wrong")
            with pytest.raises(ValueError):
                cloud.production_engine(*args)


def test_snapshot_evidence_is_bound_to_remote_run(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    old, new = "a" * 64, "b" * 64
    path = tmp_path / "events.jsonl"
    records = [
        dict(event="backup_start", location="remote"),
        dict(event="snapshot", location="remote", snapshot=old),
        dict(event="checked", location="remote", snapshot=old),
        dict(event="restore_verified", location="remote", original=old, snapshot=new),
        dict(event="backup_complete"),
    ]
    for record in records:
        record["time"] = (now - timedelta(hours=1)).isoformat()

    def log(rows):
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    for bad in (records[:-1], records[2:], records + records[:1], records + [dict(event="snapshot_failed")],
                [*records[:3], dict(records[3], original=new), records[4]],
                [dict(r, location="local") for r in records]):
        log(bad)
        with pytest.raises(ValueError):
            cloud.backup_status(path, now)
    log(records)
    with pytest.raises(ValueError):
        cloud.backup_status(path, now + timedelta(days=1))
    backup = cloud.backup_status(path, now)
    assert backup["snapshot"] == new
    for key in ("RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID", "DB_REF"):
        monkeypatch.setenv(key, "sandbox")
    proof = tmp_path / "drill.json"
    data = dict(format="naiwa.restore-drill.v1", project="sandbox", environment="sandbox", dbRef="sandbox",
                snapshot=new, database=True, media=True, inbox=True, avatars=True, completedAt=now.isoformat())
    proof.write_text(json.dumps(data))
    assert cloud.restore_evidence(proof, new, backup["verifiedAt"])
    for changed in (dict(inbox=False), dict(environment="other"), dict(snapshot=old), dict(database=1)):
        proof.write_text(json.dumps({**data, **changed}))
        assert not cloud.restore_evidence(proof, new, backup["verifiedAt"])


def test_r2_only_reads_distinct_objects(monkeypatch):
    raw = sample((400, 300))
    item = ArchiveItem(id=1, width=400, height=300, extension="png", sha256=sha256(raw).hexdigest())
    keys = []

    def get_object(**kw):
        keys.append(kw["Key"])
        return {"Body": BytesIO(raw)}

    def head_object(**kw):
        keys.append(kw["Key"])
        return {"ContentLength": 123}

    client = SimpleNamespace(get_object=get_object, head_object=head_object, close=lambda: None)
    module = SimpleNamespace(client=lambda *a, **kw: client, Config=lambda **kw: None)
    monkeypatch.setattr(cloud, "import_module", lambda name: module)
    for key in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
        monkeypatch.setenv(key, "a" * 32)
    assert cloud.sample_r2(item) == 2
    assert keys == [item.r2_key("original"), item.r2_key("320")]
    item.sha256 = "0" * 64
    with pytest.raises(ValueError, match="R2"):
        cloud.sample_r2(item)


@pytest.mark.skipif(os.getenv("NAIWA_TEST_POSTGRES") != "1", reason="requires isolated PostgreSQL")
def test_preflight_read_only_and_no_ids_consumed(tmp_path):
    root = tmp_path / "target"
    media = root / "media"
    media.mkdir(parents=True)
    raw = sample((700, 410))
    with store(tmp_path / "from") as left, store(media) as right:
        ingest(raw, Metadata(name="private-name"), tmp_path / "from", left)
        ingest(sample((100, 40)), Metadata(tag=["private-tag"]), tmp_path / "from", left)
        path, _ = package(left, tmp_path / "from", "fixture", tmp_path / "out")
        ingest(raw, Metadata(name="private-name"), media, right)
        statements = []

        def observe(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement.strip().split()[0].upper())

        def inspect():
            report = preflight.Report(False)
            preflight.inspect_target(right, root, report, path)
            return report.result()

        event.listen(right, "before_cursor_execute", observe)
        result = inspect()
        assert set(statements) <= {"SELECT", "SHOW", "SET"}
        assert "private-" not in json.dumps(result)
        assert result["status"] == "PASS"
        checks = {row["check"]: row for row in result["checks"]}
        assert checks["projection"]["counts"] == {"publish": 1, "duplicate": 1}
        assert checks["identity"]["sequenceLast"] == checks["identity"]["maxId"] == 1
        assert not (root / "inbox").exists() and not (root / "reports").exists()
        assert ingest(sample((200, 50)), Metadata(), media, right).id == 2
        assert checks["schema_objects"]["uniqueDigest"]
        (media / "original/1.png").write_bytes(b"wrong")
        assert inspect()["status"] == "BLOCKED"


def test_cloud_missing_snapshot_is_blocked(tmp_path):
    report = preflight.Report(True)
    preflight.inspect_cloud(tmp_path, [], None, report)
    assert {r["check"] for r in report.checks if r["status"] == "BLOCKED"} == {
        "r2_sample", "remote_backup", "full_restore_record"
    }


@pytest.mark.parametrize("leaf", ["original", "320", "640", "inbox"])
def test_read_only_destination_blocks_storage(tmp_path, monkeypatch, leaf):
    for name in ("original", "320", "640", "inbox"):
        (tmp_path / name).mkdir()
    report = preflight.Report(True)
    with monkeypatch.context() as patch:
        patch.setattr(os, "access", lambda path, mode: path != tmp_path / leaf or not mode & os.W_OK)
        preflight.inspect_files(tmp_path, tmp_path / "inbox", [], {}, 1, report)
    assert next(c for c in report.checks if c["check"] == "storage")["status"] == "BLOCKED"


@pytest.mark.skipif(os.getenv("NAIWA_TEST_POSTGRES") != "1", reason="requires isolated PostgreSQL")
@pytest.mark.parametrize("definition", [
    "(id) WHERE deleted_at IS NULL AND merged_into_id IS NULL",
    "(likes, id) WHERE deleted_at IS NULL",
])
def test_rank_index_name_alone_does_not_prove_coverage(tmp_path, definition):
    with store(tmp_path) as engine:
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP INDEX ix_memes_visible_rank")
            conn.exec_driver_sql("CREATE INDEX ix_memes_visible_rank ON memes " + definition)
        report = preflight.Report(False)
        preflight.inspect_database(engine, report)
        assert next(c for c in report.checks if c["check"] == "schema_objects")["visibleRank"] is False
        assert report.result()["status"] == "BLOCKED"


@pytest.mark.skipif(os.getenv("NAIWA_TEST_POSTGRES") != "1", reason="requires isolated PostgreSQL")
@pytest.mark.parametrize("table", ["memes", "tags", "series"])
def test_projected_ids_must_fit_without_consuming_a_value(tmp_path, table):
    source, target = tmp_path / "source", tmp_path / "target"
    with store(source) as left, store(target / "media") as right:
        for n in range(3):
            raw = sample((120 + n, 50))
            labels = Metadata(tag=[f"tag{n}"], series=f"series{n}")
            assert ingest(raw, labels, source, left).id == n + 1
            if n == 0:
                assert ingest(raw, labels, target / "media", right).id == 1
        path, _ = package(left, source, "fixture", tmp_path / "packages")
        # One duplicate and two new rows. An exact fit must pass.
        for limit, expected in [(3, "PASS"), (2, "BLOCKED")]:
            with right.begin() as conn:
                conn.exec_driver_sql(f"ALTER SEQUENCE {table}_id_seq MAXVALUE {limit}")
            report = preflight.Report(False)
            preflight.inspect_target(right, target, report, path)
            assert report.result()["status"] == expected
            with right.connect() as conn:
                assert conn.exec_driver_sql(f"SELECT last_value FROM {table}_id_seq").scalar_one() == 1
        assert next(c for c in report.checks if c["check"] == "id_capacity")["insufficient"] == [table]


@pytest.mark.skipif(os.getenv("NAIWA_TEST_POSTGRES") != "1", reason="requires isolated PostgreSQL")
@pytest.mark.parametrize("table", ["memes", "tags", "series"])
def test_restarted_sequence_counts_the_actual_uncalled_id(tmp_path, table):
    source, target = tmp_path / "source", tmp_path / "target"
    target.mkdir()
    with store(source) as left, store(target / "media") as right:
        for n in range(2):
            ingest(sample((120 + n, 50)), Metadata(tag=[f"tag{n}"], series=f"series{n}"), source, left)
        path, _ = package(left, source, "fixture", tmp_path / "packages")
        for restart, expected in [(2, "PASS"), (3, "BLOCKED")]:
            with right.begin() as conn:
                conn.exec_driver_sql(f"ALTER SEQUENCE {table}_id_seq MAXVALUE 3 RESTART WITH {restart}")
            report = preflight.Report(False)
            preflight.inspect_target(right, target, report, path)
            assert report.result()["status"] == expected
            with right.connect() as conn:
                state = conn.exec_driver_sql(f"SELECT last_value, is_called FROM {table}_id_seq").one()
                assert state == (restart, False)
        assert next(c for c in report.checks if c["check"] == "id_capacity")["insufficient"] == [table]


@pytest.mark.skipif(os.getenv("NAIWA_TEST_POSTGRES") != "1", reason="requires isolated PostgreSQL")
@pytest.mark.parametrize("table, change", [
    ("tags", "ALTER COLUMN id DROP DEFAULT"),
    ("series", "ALTER COLUMN id SET DEFAULT nextval('tags_id_seq')"),
    ("series", "DROP CONSTRAINT series_name_key"),
    ("tags", "DROP CONSTRAINT tags_name_key, ADD UNIQUE (name) DEFERRABLE"),
    ("tags", "DROP CONSTRAINT tags_name_key, ADD UNIQUE (name, id)"),
])
def test_label_insert_requires_the_bound_default_and_a_conflict_arbiter(tmp_path, table, change):
    with store(tmp_path) as engine:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"ALTER TABLE {table} {change}")
            assert conn.exec_driver_sql(f"SELECT pg_get_serial_sequence('{table}', 'id')").scalar_one()
        report = preflight.Report(False)
        preflight.inspect_database(engine, report)
        check = next(c for c in report.checks if c["check"] == "schema_objects")
        assert check["status"] == "BLOCKED"
        assert check["invalidLabelTables"] == [table]
