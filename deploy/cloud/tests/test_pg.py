from unittest.mock import MagicMock, patch

import pytest


@pytest.mark.parametrize("missing", [0, 1])
def test_dump_checks_role_policies_and_exported_snapshot(tmp_path, monkeypatch, missing):
    monkeypatch.setenv("NAIWA_BACKUP_HOME", str(tmp_path))
    monkeypatch.setenv("NAIWA_PG_BIN", str(tmp_path))
    monkeypatch.setenv("NAIWA_STORAGE", str(tmp_path))
    monkeypatch.setenv("PGUSER", "naiwa_backup")
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    from deploy.cloud.admin import cloud_backup as b

    monkeypatch.setattr(b, "LOG", tmp_path / "events.jsonl")
    db = MagicMock()
    tables = [("public", "users")] + [("naiwa_ops", "t" + str(n)) for n in range(22)]

    def execute(query):
        rows = MagicMock()
        rows.fetchone.return_value = (1,)
        if "pg_export_snapshot" in str(query):
            rows.fetchone.return_value = ("snapshot-1",)
        if "pg_policies" in str(query):
            rows.fetchone.return_value = (missing,)
        if "SELECT schemaname" in str(query):
            rows.fetchall.return_value = tables
        return rows

    db.execute.side_effect = execute
    with patch.object(b.psycopg, "connect") as connect, patch.object(b, "run") as run:
        connect.return_value.__enter__.return_value = db
        if missing:
            with pytest.raises(RuntimeError, match="read policy missing"):
                b.database(tmp_path)
            run.assert_not_called()
            return
        counts, _, _, _ = b.database(tmp_path)
        assert len(counts) == 23
        dump, restore = run.call_args_list
        assert "--snapshot=snapshot-1" in dump.args[0]
        assert "--enable-row-security" in dump.args[0]
        assert "--schema=naiwa_ops" in dump.args[0]
        assert dump.kwargs["forward"] == ("PG",)
        assert restore.args[0][0].endswith("pg_restore")
