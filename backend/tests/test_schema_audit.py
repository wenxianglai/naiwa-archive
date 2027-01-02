"""Offline report checks plus an isolated PostgreSQL exercise with no TCP listener."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import SQLAlchemyError

from scripts import schema_audit as audit
from tests.test_restore_drill import local_postgres as local_postgres, project as project


def table_entry(schema, name, rls=False):
    return audit.Entry(kind="table", path=[schema, name], fields=dict(
        kind="r", persistence="p", replica_identity="d", owner="fixture", rls=rls,
        force_rls=False, security_invoker=None, security_barrier=None, check_option=None,
        parents=[], view_sha256=None, partition_key_sha256=None, partition_bound_sha256=None,
    ))


def sample():
    return audit.Snapshot(
        format="naiwa-schema-v1", captured_at="2026-01-01T00:00:00Z", postgres="17.12",
        repository_heads=["pg_0011"], revisions=["pg_0011"], revision_status="ok",
        objects=[table_entry("public", "alembic_version")],
    )


def test_offline_compare_and_no_overwrite(tmp_path, monkeypatch, capsys):
    first = sample()
    second = sample()
    second.objects[0].fields["rls"] = True
    second.objects.append(table_entry("naiwa_ops", "publish", rls=True))
    left, right, report = (tmp_path / name for name in ("A.json", "B.json", "report.json"))
    audit.save(left, first.model_dump())
    audit.save(right, second.model_dump())
    monkeypatch.setattr(audit, "database", lambda: pytest.fail("offline comparison opened a database"))
    args = ["compare", str(left), str(right)]
    assert audit.main(args) == 0
    assert audit.main([*args, "--strict", "--output", str(report)]) == 2
    assert "REVIEW REQUIRED" in capsys.readouterr().out
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["review_required"]
    ops, table = data["changes"]
    assert ops["scope"] == "operations" and ops["action"] == "added"
    assert table["before"] == {"rls": False} and table["after"] == {"rls": True}
    assert audit.compare(second, first)["changes"][0]["action"] == "removed"
    assert audit.main([*args, "--output", str(left)]) == 1
    assert audit.read_snapshot(left) == first


def test_revision_mismatch_and_unreadable_never_look_aligned():
    a, b = sample(), sample()
    b.revisions = ["pg_0019"]
    assert audit.compare(a, b)["review_required"]
    assert audit.compare(b, b)["review_required"]
    b.revisions, b.revision_status = [], "denied"
    assert audit.compare(b, b)["review_required"]
    b = sample()
    b.captured_at = "2026-02-01T00:00:00Z"
    assert not audit.compare(a, b)["review_required"]


@pytest.mark.parametrize("issue", ["format", "duplicate", "inconsistent", "broken"])
def test_bad_inputs_fail_without_echoing_contents(tmp_path, issue, capsys):
    document = sample().model_dump()
    if issue == "format":
        document["format"] = "untrusted-data"
    if issue == "duplicate":
        document["objects"] *= 2
    if issue == "inconsistent":
        document["revisions"] = []
    path = tmp_path / "snapshot.json"
    path.write_text("untrusted-data" if issue == "broken" else json.dumps(document), encoding="utf-8")
    assert audit.main(["compare", str(path), str(path)]) == 1
    assert "untrusted-data" not in capsys.readouterr().err


def test_connection_error_is_sanitized(capsys):
    with patch.object(audit, "database", side_effect=SQLAlchemyError("private-connection-value")):
        assert audit.main(["show"]) == 1
    assert "private-connection-value" not in capsys.readouterr().err


@pytest.mark.parametrize("fields", [
    {"rls": 0}, {"parents": "public.a"}, {"view_sha256": "private-definition"},
    {"extension": "private-value"},
])
def test_invalid_catalog_fields_never_pass_or_reach_report(tmp_path, capsys, fields):
    source, target, report = (tmp_path / name for name in ("A.json", "B.json", "diff.json"))
    document = sample().model_dump()
    audit.save(source, document)
    document["objects"][0]["fields"].update(fields)
    audit.save(target, document)
    assert audit.main(["compare", str(source), str(target), "--strict", "--output", str(report)]) == 1
    assert not report.exists()
    captured = capsys.readouterr()
    assert "private-" not in captured.out + captured.err


def test_legacy_snapshots_require_recapture_even_when_identical(tmp_path, capsys):
    document = sample().model_dump()
    for key in ("replica_identity", "parents", "security_barrier", "check_option"):
        del document["objects"][0]["fields"][key]
    path = tmp_path / "older.json"
    audit.save(path, document)
    args = ["compare", str(path), str(path)]
    assert audit.main(args) == 0
    report = tmp_path / "report.json"
    assert audit.main([*args, "--strict", "--output", str(report)]) == 2
    assert "重新采集" in capsys.readouterr().out
    result = json.loads(report.read_bytes())
    assert result["review_required"] and not result["changes"]
    assert result["source"]["incomplete"] and result["target"]["incomplete"]

    # Owner was present even in the earliest v1 files. Its absence is a format error.
    del document["objects"][0]["fields"]["owner"]
    path.write_text(json.dumps(document), encoding="utf-8")
    assert audit.main(args) == 1


def test_boolean_cannot_stand_in_for_a_column_position(tmp_path):
    document = sample().model_dump()
    column = dict(position=True, type="text", nullable=False, identity="", generated="", collation="default",
                  default_sha256=None, not_null_pending=False, not_null_no_inherit=False)
    document["objects"].append(dict(kind="column", path=["public", "alembic_version", "version_num"], fields=column))
    path = tmp_path / "snapshot.json"
    audit.save(path, document)
    assert audit.main(["compare", str(path), str(path)]) == 1


def test_live_snapshot_drift_and_privacy(local_postgres, tmp_path, capsys):
    engine = local_postgres
    baseline = audit.capture(engine)
    assert baseline.aligned
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE SCHEMA naiwa_ops")
        conn.exec_driver_sql("CREATE TYPE public.audit_state AS ENUM ('private-a', 'private-c')")
        conn.exec_driver_sql("CREATE TYPE naiwa_ops.audit_state AS ENUM ('private-ops')")
        conn.exec_driver_sql("CREATE TABLE naiwa_ops.publish (id bigint PRIMARY KEY)")
        conn.exec_driver_sql("""CREATE TABLE public.audit_example (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, label text DEFAULT 'private-default',
            other bigint REFERENCES naiwa_ops.publish(id), CHECK(label <> 'private-check'))""")
        conn.exec_driver_sql("INSERT INTO public.audit_example(label) VALUES ('private-row')")
        conn.exec_driver_sql("CREATE INDEX ix_example ON public.audit_example(label) WHERE label <> 'private-index'")
        conn.exec_driver_sql("""CREATE FUNCTION public.audit_func() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN NEW.label := 'private-function'; RETURN NEW; END $$""")
        conn.exec_driver_sql("""CREATE TRIGGER example BEFORE INSERT ON public.audit_example
            FOR EACH ROW EXECUTE FUNCTION public.audit_func()""")
        conn.exec_driver_sql("ALTER TABLE public.audit_example ENABLE ROW LEVEL SECURITY")
        conn.exec_driver_sql("CREATE POLICY example ON public.audit_example USING (label <> 'private-policy')")
        conn.exec_driver_sql("CREATE ROLE audit_reader LOGIN")
        conn.exec_driver_sql("GRANT SELECT (label) ON public.audit_example TO audit_reader")
        conn.exec_driver_sql("CREATE SCHEMA ignored")
        conn.exec_driver_sql("CREATE TABLE ignored.private_table (x text)")
        conn.exec_driver_sql("CREATE TYPE ignored.audit_state AS ENUM ('private-ignored')")

    statements = []

    def observe(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.strip().split()[0])
        if "FROM pg_class c JOIN pg_namespace" in statement:
            cursor.execute("SHOW transaction_read_only")
            assert cursor.fetchone()[0] == "on"

    event.listen(engine, "before_cursor_execute", observe)
    try:
        snapshot = audit.capture(engine)
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert set(statements) == {"SET", "SHOW", "SELECT", "WITH", "SAVEPOINT", "RELEASE"}
    assert "private-" not in snapshot.model_dump_json()
    assert "private_table" not in snapshot.model_dump_json()
    assert {o.kind for o in snapshot.objects} == set(audit.QUERIES)
    limited = create_engine(engine.url.set(username="audit_reader"))
    try:
        assert audit.capture(limited).revision_status == "denied"
    finally:
        limited.dispose()
    changes = audit.compare(baseline, snapshot)["changes"]
    assert any(c["kind"] == "grant" and "audit_reader" in c["path"] for c in changes)
    assert any(c["kind"] == "constraint" and c["after"].get("kind") == "f" for c in changes)
    assert any(c["kind"] == "sequence" and c["after"]["owned_column"] == "id" for c in changes)
    assert [c["path"] for c in changes if c["kind"] == "enum"] == [
        ["naiwa_ops", "audit_state"], ["public", "audit_state"],
    ]
    assert not audit.compare(snapshot, audit.capture(engine))["review_required"]
    with engine.begin() as conn:
        conn.exec_driver_sql("REVOKE USAGE ON TYPE public.audit_state FROM PUBLIC")
    change, = audit.compare(snapshot, audit.capture(engine))["changes"]
    assert change["kind"] == "grant" and change["action"] == "removed"
    assert change["path"][:-1] == ["public", "enum", "audit_state", "PUBLIC", "USAGE"]
    with engine.begin() as conn:
        conn.exec_driver_sql("GRANT USAGE ON TYPE public.audit_state TO PUBLIC")
        conn.exec_driver_sql("ALTER TYPE public.audit_state ADD VALUE 'private-b' BEFORE 'private-c'")
    extended = audit.capture(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TYPE public.audit_state")
        conn.exec_driver_sql("CREATE TYPE public.audit_state AS ENUM ('private-a', 'private-c', 'private-b')")
    reordered = audit.capture(engine)
    for before, after in ((snapshot, extended), (extended, reordered)):
        assert "private-" not in after.model_dump_json()
        change, = audit.compare(before, after)["changes"]
        assert change["kind"] == "enum" and change["path"] == ["public", "audit_state"]
        assert set(change["before"]) == set(change["after"]) == {"labels_sha256"}
    snapshot = reordered
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE public.audit_example ALTER label SET DEFAULT 'private-change'")
        conn.exec_driver_sql("ALTER TABLE public.audit_example ALTER label SET NOT NULL")
        conn.exec_driver_sql("ALTER TABLE public.audit_example FORCE ROW LEVEL SECURITY")
        conn.exec_driver_sql("UPDATE public.alembic_version SET version_num='pg_9999'")
    out = tmp_path / "snapshot.json"
    assert audit.main(["export", str(out), "--strict"]) == 2
    after = audit.read_snapshot(out)
    assert after.revisions == ["pg_9999"]
    assert "private-" not in out.read_text(encoding="utf-8")
    diff = audit.compare(snapshot, after)["changes"]
    assert {key for change in diff for key in change["after"]} == {"nullable", "default_sha256", "force_rls"}
    assert audit.main(["export", str(out)]) == 1
    assert "private-" not in capsys.readouterr().out
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE public.alembic_version ENABLE ROW LEVEL SECURITY")
    assert audit.capture(engine).revisions == ["pg_9999"]  # Fixture owner can still read through RLS.
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE public.alembic_version")
    assert audit.capture(engine).revision_status == "absent"


def test_view_security_options(local_postgres):
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("CREATE VIEW public.audit_view AS SELECT version_num FROM public.alembic_version")
    for option in ("security_invoker", "security_barrier"):
        baseline = audit.capture(local_postgres)
        with local_postgres.begin() as conn:
            conn.exec_driver_sql(f"ALTER VIEW public.audit_view SET ({option} = false)")
        assert not audit.compare(baseline, audit.capture(local_postgres))["review_required"]

        with local_postgres.begin() as conn:
            conn.exec_driver_sql(f"ALTER VIEW public.audit_view SET ({option} = on)")
        report = audit.compare(baseline, audit.capture(local_postgres))
        assert report["review_required"]
        change, = report["changes"]
        assert change["path"] == ["public", "audit_view"]
        assert change["before"] == {option: False}
        assert change["after"] == {option: True}

    for before, after in ((None, "local"), ("local", "cascaded")):
        baseline = audit.capture(local_postgres)
        with local_postgres.begin() as conn:
            conn.exec_driver_sql(f"ALTER VIEW public.audit_view SET (check_option = '{after}')")
        change, = audit.compare(baseline, audit.capture(local_postgres))["changes"]
        assert change["path"] == ["public", "audit_view"]
        assert change["before"] == {"check_option": before}
        assert change["after"] == {"check_option": after}


def test_relation_identity_and_persistence(local_postgres):
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE public.a (id int) PARTITION BY LIST (id)")
        conn.exec_driver_sql("CREATE TABLE public.b (id int) PARTITION BY LIST (id)")
        conn.exec_driver_sql("CREATE TABLE public.child PARTITION OF public.a FOR VALUES IN (1)")
        conn.exec_driver_sql("CREATE SEQUENCE public.counter")
        conn.exec_driver_sql("CREATE TABLE public.replica (x int NOT NULL, y int NOT NULL)")
        conn.exec_driver_sql("CREATE UNIQUE INDEX by_x ON public.replica (x)")
        conn.exec_driver_sql("CREATE UNIQUE INDEX by_y ON public.replica (y)")
    baseline = audit.capture(local_postgres)
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE public.a DETACH PARTITION public.child")
        conn.exec_driver_sql("ALTER TABLE public.b ATTACH PARTITION public.child FOR VALUES IN (1)")
        conn.exec_driver_sql("ALTER SEQUENCE public.counter SET UNLOGGED")
        conn.exec_driver_sql("ALTER TABLE public.replica REPLICA IDENTITY FULL")
    changes = audit.compare(baseline, audit.capture(local_postgres))["changes"]
    assert {tuple(c["path"]): c["after"] for c in changes} == {
        ("public", "child"): {"parents": ["public.b"]},
        ("public", "counter"): {"persistence": "u"},
        ("public", "replica"): {"replica_identity": "f"},
    }

    with local_postgres.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE public.replica REPLICA IDENTITY USING INDEX by_x")
    by_x = audit.capture(local_postgres)
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE public.replica REPLICA IDENTITY USING INDEX by_y")
    changes = audit.compare(by_x, audit.capture(local_postgres))["changes"]
    assert {tuple(c["path"]): c["after"] for c in changes} == {
        ("public", "replica", "by_x"): {"replica_identity": False},
        ("public", "replica", "by_y"): {"replica_identity": True},
    }


def test_timestamp_default_session_settings(local_postgres):
    def capture_with(options):
        engine = create_engine(local_postgres.url, connect_args={"options": options})
        try:
            with engine.connect() as conn:
                zone = conn.exec_driver_sql("SHOW TimeZone").scalar_one()
            result = audit.capture(engine)
            with engine.connect() as conn:
                assert conn.exec_driver_sql("SHOW TimeZone").scalar_one() == zone
            return result
        finally:
            engine.dispose()

    with local_postgres.begin() as conn:
        conn.exec_driver_sql("""CREATE TABLE public.events (
            at_time timestamptz DEFAULT '2026-02-03 04:05:06+00',
            duration interval DEFAULT '1 day 02:03', value bytea DEFAULT 'example',
            measurement double precision DEFAULT 1.23456789123456)""")
    baseline = capture_with("-c TimeZone=UTC -c DateStyle=ISO,MDY")
    shanghai = ("-c TimeZone=Asia/Shanghai -c DateStyle=SQL,DMY -c IntervalStyle=iso_8601 "
                "-c bytea_output=escape -c quote_all_identifiers=on -c extra_float_digits=-2")
    assert not audit.compare(baseline, capture_with(shanghai))["review_required"]
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE public.events ALTER at_time SET DEFAULT '2026-02-03 04:05:07+00'")
    report = audit.compare(baseline, capture_with(shanghai))
    assert report["review_required"]
    change, = report["changes"]
    assert change["path"] == ["public", "events", "at_time"]
    assert set(change["after"]) == {"default_sha256"}


def test_unobserved_foreign_keys_and_legacy_snapshots(tmp_path):
    snapshot = sample()
    snapshot.objects.append(audit.Entry(
        kind="constraint", path=["public", "items", "items_fk"],
        fields=dict(kind="f", validated=True, deferrable=False, deferred=False,
                    definition_sha256="a" * 64, fk_triggers=[]),
    ))
    assert audit.compare(snapshot, snapshot)["review_required"]
    with patch.object(audit, "database"), patch.object(audit, "capture", return_value=snapshot):
        assert audit.main(["show", "--strict"]) == 2
        assert audit.main(["export", str(tmp_path / "empty.json"), "--strict"]) == 2
    snapshot.objects[-1].fields["fk_triggers"] = ["malformed/O"]
    with pytest.raises(ValueError, match="invalid foreign key trigger"):
        audit.Snapshot.model_validate(snapshot.model_dump())
    del snapshot.objects[-1].fields["fk_triggers"]
    old = audit.Snapshot.model_validate(snapshot.model_dump())
    assert old.incomplete and audit.compare(old, old)["review_required"]


def test_foreign_key_trigger_modes(local_postgres, tmp_path, capsys):
    engine = local_postgres

    def change(statement):
        with engine.begin() as conn:
            conn.exec_driver_sql(statement)
        return audit.capture(engine)

    baseline = audit.capture(engine)
    path = ["public", "restore_sources", "restore_sources_meme_id_fkey"]
    disabled = change("ALTER TABLE public.restore_sources DISABLE TRIGGER ALL")
    report = audit.compare(baseline, disabled)
    assert report["review_required"]
    diff, = report["changes"]
    assert diff["path"] == path and set(diff["after"]) == {"fk_triggers"}
    assert len(diff["after"]["fk_triggers"]) == 4
    assert "RI_ConstraintTrigger" not in json.dumps(diff)
    assert report["target"]["foreign_keys_for_review"] == [path]
    assert audit.compare(disabled, disabled)["review_required"]
    bad = tmp_path / "disabled.json"
    audit.save(bad, disabled.model_dump())
    assert audit.main(["compare", str(bad), str(bad), "--strict"]) == 2
    assert path[-1] in capsys.readouterr().out

    restored = change("ALTER TABLE public.restore_sources ENABLE TRIGGER ALL")
    assert not audit.compare(baseline, restored)["review_required"]
    # The parent's delete action also belongs to this FK.
    with engine.connect() as conn:
        trigger = conn.exec_driver_sql("""
            SELECT quote_ident(t.tgname) FROM pg_trigger t JOIN pg_constraint k ON k.oid=t.tgconstraint
            WHERE k.conrelid='public.restore_sources'::regclass AND k.contype='f'
              AND t.tgrelid='public.memes'::regclass AND t.tgtype & 8 <> 0
        """).scalar_one()
    replica = change(f"ALTER TABLE public.memes ENABLE REPLICA TRIGGER {trigger}")
    assert path in replica.foreign_keys_for_review
    always = change(f"ALTER TABLE public.memes ENABLE ALWAYS TRIGGER {trigger}")
    assert not always.foreign_keys_for_review
    assert audit.compare(baseline, always)["review_required"]
    change("ALTER TABLE public.memes ENABLE TRIGGER ALL")
    rebuilt = change("ALTER TABLE public.restore_sources DROP CONSTRAINT restore_sources_meme_id_fkey, "
                     "ADD CONSTRAINT restore_sources_meme_id_fkey FOREIGN KEY (meme_id) "
                     "REFERENCES public.memes(id) ON DELETE CASCADE")
    assert not audit.compare(baseline, rebuilt)["review_required"]


def test_not_null_validation_on_postgres_18(local_postgres):
    with local_postgres.begin() as conn:
        if int(conn.exec_driver_sql("SHOW server_version_num").scalar_one()) < 180000:
            pytest.skip("NOT NULL NOT VALID requires PostgreSQL 18")
        conn.exec_driver_sql("CREATE TABLE public.pending (x int)")
        conn.exec_driver_sql("ALTER TABLE public.pending ADD CONSTRAINT x_nn NOT NULL x NOT VALID")
    pending = audit.capture(local_postgres)
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE public.pending VALIDATE CONSTRAINT x_nn")
    validated = audit.capture(local_postgres)
    change, = audit.compare(pending, validated)["changes"]
    assert change["path"] == ["public", "pending", "x"]
    assert change["before"] == {"not_null_pending": True}
    assert change["after"] == {"not_null_pending": False}
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE public.pending ALTER CONSTRAINT x_nn NO INHERIT")
    change, = audit.compare(validated, audit.capture(local_postgres))["changes"]
    assert change["after"] == {"not_null_no_inherit": True}


def test_visible_column_order(local_postgres):
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE public.pair (a text, obsolete text, b text)")
        conn.exec_driver_sql("ALTER TABLE public.pair DROP COLUMN obsolete")
    baseline = audit.capture(local_postgres)
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("DROP TABLE public.pair")
        conn.exec_driver_sql("CREATE TABLE public.pair (a text, b text)")
    assert not audit.compare(baseline, audit.capture(local_postgres))["review_required"]

    with local_postgres.begin() as conn:
        conn.exec_driver_sql("DROP TABLE public.pair")
        conn.exec_driver_sql("CREATE TABLE public.pair (b text, a text)")
    report = audit.compare(baseline, audit.capture(local_postgres))
    assert report["review_required"]
    assert [(c["path"], c["before"], c["after"]) for c in report["changes"]] == [
        (["public", "pair", "a"], {"position": 1}, {"position": 2}),
        (["public", "pair", "b"], {"position": 2}, {"position": 1}),
    ]


def test_admin_health_column_grants_and_rls(local_postgres):
    """Exercise the actual deployment grant in a private cluster only."""
    engine = local_postgres
    grant = Path(__file__).resolve().parents[2] / "deploy/database/03_admin_health.sql"
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE ROLE naiwa_admin LOGIN")
        conn.exec_driver_sql("CREATE ROLE naiwa_publisher NOLOGIN")
        conn.exec_driver_sql("CREATE SCHEMA naiwa_ops")
        conn.exec_driver_sql("CREATE TABLE naiwa_ops.publish (queued_at timestamptz)")
        conn.exec_driver_sql("ALTER TABLE public.alembic_version ENABLE ROW LEVEL SECURITY")
        conn.exec_driver_sql("GRANT SELECT (version_num) ON public.alembic_version TO naiwa_admin")
    admin = create_engine(engine.url.set(username="naiwa_admin"))
    try:
        assert audit.capture(admin).revision_status == "denied"  # no policy
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql(grant.read_text(encoding="utf-8"))
            # A role with no previous grants gains only the two media columns.
            assert conn.exec_driver_sql("""
                SELECT attname FROM pg_attribute
                WHERE attrelid = 'public.memes'::regclass AND attnum > 0 AND NOT attisdropped
                  AND has_column_privilege('naiwa_publisher', attrelid, attnum, 'SELECT')
                ORDER BY attname
            """).scalars().all() == ["duration_ms", "frame_count"]
            assert not conn.exec_driver_sql("""
                SELECT has_any_column_privilege('naiwa_publisher', 'public.memes', 'INSERT, UPDATE')
            """).scalar_one()
        with admin.connect() as conn:
            assert not conn.exec_driver_sql(
                "SELECT has_table_privilege('public.alembic_version','SELECT')"
            ).scalar_one()
        snapshot = audit.capture(admin)
        assert snapshot.aligned and snapshot.revisions == ["pg_0020"]
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE public.private_gate (enabled boolean)")
            conn.exec_driver_sql("ALTER POLICY naiwa_admin_health ON public.alembic_version "
                                 "USING (EXISTS (SELECT 1 FROM public.private_gate))")
        denied = audit.capture(admin)
        assert denied.revision_status == "denied" and denied.objects
        with engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE public.alembic_version DISABLE ROW LEVEL SECURITY")
            conn.exec_driver_sql("DELETE FROM public.alembic_version")
        assert audit.capture(admin).revision_status == "empty"
    finally:
        admin.dispose()
