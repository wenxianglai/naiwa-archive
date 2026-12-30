"""Offline report checks plus an isolated PostgreSQL exercise with no TCP listener."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import SQLAlchemyError

from scripts import schema_audit as audit
from tests.test_restore_drill import local_postgres as local_postgres, project as project


def sample():
    return audit.Snapshot(
        format="naiwa-schema-v1", captured_at="2026-01-01T00:00:00Z", postgres="17.12",
        repository_heads=["pg_0011"], revisions=["pg_0011"], revision_status="ok",
        objects=[audit.Entry(kind="table", path=["public", "alembic_version"], fields={"rls": False})],
    )


def test_offline_compare_and_no_overwrite(tmp_path, monkeypatch, capsys):
    first = sample()
    second = sample()
    second.objects[0].fields["rls"] = True
    second.objects.append(audit.Entry(kind="table", path=["naiwa_ops", "publish"], fields={"rls": True}))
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


def test_live_snapshot_drift_and_privacy(local_postgres, tmp_path, capsys):
    engine = local_postgres
    baseline = audit.capture(engine)
    assert baseline.aligned
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE SCHEMA naiwa_ops")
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
    assert not audit.compare(snapshot, audit.capture(engine))["review_required"]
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


def test_view_security_invoker(local_postgres):
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("CREATE VIEW public.audit_view AS SELECT version_num FROM public.alembic_version")
    baseline = audit.capture(local_postgres)
    with local_postgres.begin() as conn:
        conn.exec_driver_sql("ALTER VIEW public.audit_view SET (security_invoker = false)")
    assert not audit.compare(baseline, audit.capture(local_postgres))["review_required"]

    with local_postgres.begin() as conn:
        conn.exec_driver_sql("ALTER VIEW public.audit_view SET (security_invoker = on)")
    report = audit.compare(baseline, audit.capture(local_postgres))
    assert report["review_required"]
    change, = report["changes"]
    assert change["path"] == ["public", "audit_view"]
    assert change["before"] == {"security_invoker": False}
    assert change["after"] == {"security_invoker": True}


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
        conn.exec_driver_sql("CREATE SCHEMA naiwa_ops")
        conn.exec_driver_sql("CREATE TABLE naiwa_ops.publish (queued_at timestamptz)")
        conn.exec_driver_sql("ALTER TABLE public.alembic_version ENABLE ROW LEVEL SECURITY")
        conn.exec_driver_sql("GRANT SELECT (version_num) ON public.alembic_version TO naiwa_admin")
    admin = create_engine(engine.url.set(username="naiwa_admin"))
    try:
        assert audit.capture(admin).revision_status == "denied"  # no policy
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql(grant.read_text(encoding="utf-8"))
        with admin.connect() as conn:
            assert not conn.exec_driver_sql(
                "SELECT has_table_privilege('public.alembic_version','SELECT')"
            ).scalar_one()
        snapshot = audit.capture(admin)
        assert snapshot.aligned and snapshot.revisions == ["pg_0019"]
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
