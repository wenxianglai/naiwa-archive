"""只向新建的本机 PostgreSQL 17 容器写入合成数据。"""
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine
from sqlalchemy.exc import DBAPIError, ProgrammingError

SQL = Path(__file__).resolve().parent
BACKEND = SQL.parents[1] / "backend"
QUEUE_COUNTS = (
    "SELECT count(*), count(*) FILTER (WHERE queued_at < now() - interval '15 minutes') "
    "FROM naiwa_ops.publish"
)


def check_migration_grant_guard(engine):
    # 在测试事务中执行 04 正文。即使意外获准，关闭连接也会回滚临时权限。
    lines = (SQL / "04_migration_likes.sql").read_text(encoding="utf-8").splitlines()
    body = "\n".join(lines[lines.index("BEGIN;") + 1:lines.index("COMMIT;")])
    for table in ("visitors", "memes"):
        with engine.connect() as conn:
            conn.exec_driver_sql(f"GRANT DELETE ON public.{table} TO naiwa_admin")
            try:
                conn.exec_driver_sql(body, execution_options={"no_parameters": True})
            except DBAPIError as error:
                if error.orig.sqlstate != "P0001":  # RAISE EXCEPTION
                    raise
            else:
                raise AssertionError(f"后台已有 {table} 删除权限时不应继续授权")


def check_preflight(engine):
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    from scripts.migration_preflight import (
        Report, check_id_capacity, invalid_label_tables, production_checks, sequence_capacity,
    )

    def statuses(change=None):
        # 每个场景独立事务，离开连接时回滚 DDL、授权和角色切换。
        with engine.connect() as conn:
            if change:
                conn.exec_driver_sql(change)
            conn.exec_driver_sql("SET LOCAL ROLE naiwa_admin")
            conn.exec_driver_sql("SET LOCAL search_path = pg_catalog, public, pg_temp")
            report = Report(production=True)
            production_checks(conn, report)
            return {item["check"]: item["status"] for item in report.checks}

    baseline = statuses()
    assert baseline and set(baseline.values()) == {"PASS"}, baseline
    # USAGE lets the admin use IDs but does not reveal a pending restart.
    # Roll back both the restart and the temporary SELECT used for comparison.
    for readable in (False, True):
        with engine.connect() as conn:
            conn.exec_driver_sql("ALTER SEQUENCE public.tags_id_seq MAXVALUE 3 RESTART WITH 3")
            if readable:
                conn.exec_driver_sql("GRANT SELECT ON SEQUENCE public.tags_id_seq TO naiwa_admin")
            conn.exec_driver_sql("SET LOCAL ROLE naiwa_admin")
            conn.exec_driver_sql("SET LOCAL search_path = pg_catalog, public, pg_temp")
            assert not invalid_label_tables(conn)
            report = Report(production=True)
            remaining = sequence_capacity(conn, "public", report)
            assert remaining["tags"] == (1 if readable else None)
            check_id_capacity(remaining, {"tags": 0}, report)
            assert report.result()["status"] == "PASS"
            check_id_capacity(remaining, {"tags": 1}, report)
            assert report.result()["status"] == ("PASS" if readable else "BLOCKED")
            assert report.checks[-1]["unknown"] == ([] if readable else ["tags"])

    for check, change in (
        ("rollback_reads", "DROP POLICY naiwa_management ON public.comments"),
        ("rollback_reads", "CREATE POLICY hidden_restore ON public.restore_sources AS RESTRICTIVE "
                           "FOR SELECT TO naiwa_admin USING (false)"),
        ("permission_publisher", "REVOKE SELECT (sha256) ON public.memes FROM naiwa_publisher"),
        ("permission_backup", "REVOKE SELECT ON public.comments FROM naiwa_backup"),
        ("permission_backup", "DROP POLICY naiwa_backup_read ON public.comments"),
        ("permission_legacy_likes", "GRANT DELETE ON public.visitors TO naiwa_admin"),
        ("permission_legacy_likes", "GRANT DELETE ON public.memes TO naiwa_admin"),
        ("permission_legacy_likes", "GRANT TRUNCATE ON public.memes TO naiwa_admin"),
        ("permission_legacy_likes", "GRANT SELECT (meme_id) ON public.visitor_likes TO naiwa_admin WITH GRANT OPTION"),
        ("publish_triggers", "CREATE OR REPLACE TRIGGER enqueue_media AFTER UPDATE ON public.memes "
                             "FOR EACH ROW EXECUTE FUNCTION naiwa_ops.enqueue()"),
        ("publish_triggers", "ALTER FUNCTION naiwa_ops.enqueue() OWNER TO naiwa_migrate"),
        ("permission_ingest", "CREATE POLICY denied ON public.tags AS RESTRICTIVE "
                              "FOR INSERT TO naiwa_admin WITH CHECK (false)"),
    ):
        actual = statuses(change)
        assert check in baseline and actual == {**baseline, check: "BLOCKED"}, (change, actual)


def assert_denied(conn, statement):
    try:
        with conn.begin_nested():
            conn.exec_driver_sql(statement)
            raise AssertionError(f"后台角色不应获准执行 {statement}")
    except ProgrammingError as error:
        if error.orig.sqlstate != "42501":
            raise


def check_admin_denials(conn):
    for statement in (
        "SELECT token_hash FROM sessions",
        "SELECT password_hash FROM users",
        "UPDATE users SET username='blocked'",
        "SELECT visitor_hash FROM visitor_likes",
        "SELECT visitor_hash FROM visitors",
        "DELETE FROM visitors",
        "DELETE FROM public.memes WHERE id=1",
        "SELECT * FROM visitor_likes",
        "INSERT INTO visitor_likes DEFAULT VALUES",
        "UPDATE visitor_likes SET meme_id=1",
        "DELETE FROM visitor_likes",
        "SELECT meme_id FROM naiwa_ops.publish",
        "SELECT digest FROM naiwa_ops.publish",
        "SELECT staged FROM naiwa_ops.publish",
        "INSERT INTO naiwa_ops.publish DEFAULT VALUES",
        "UPDATE naiwa_ops.publish SET queued_at=now()",
        "DELETE FROM naiwa_ops.publish",
        "INSERT INTO alembic_version VALUES ('invalid')",
        "UPDATE alembic_version SET version_num='invalid'",
        "DELETE FROM alembic_version",
    ):
        assert_denied(conn, statement)


def check(engine):
    def script(name):
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql((SQL / name).read_text(encoding="utf-8"), execution_options={"no_parameters": True})

    with engine.begin() as conn:
        for role in ("anon", "authenticated", "service_role", "authenticator"):
            conn.exec_driver_sql(f"CREATE ROLE {role}")
    script("01_roles.sql")
    with engine.begin() as conn:
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_migrate")
        config = Config(str(BACKEND / "alembic.ini"))
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    script("02_operations.sql")
    for _ in range(2):  # 已授权的库也能重复执行。
        script("03_admin_health.sql")
        script("05_account_controls.sql")
    script("verify.sql")
    check_migration_grant_guard(engine)
    script("04_migration_likes.sql")
    script("verify.sql")
    script("supabase-disabled-api.sql")
    with engine.connect() as conn:
        assert conn.exec_driver_sql(
            "SELECT NOT has_schema_privilege('anon', 'pgrst_no_exposed_schemas', 'USAGE')"
        ).scalar_one()
    script("supabase-disabled-api-rollback.sql")

    with engine.begin() as conn:
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_api")
        version = "SELECT version FROM naiwa_ops.revision"
        before = conn.exec_driver_sql(version).scalar_one()
        conn.exec_driver_sql("INSERT INTO users (username,password_hash) VALUES ('验证','fixture')")
        assert conn.exec_driver_sql(version).scalar_one() != before
        conn.exec_driver_sql("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES (repeat('b',64),1,now())")
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_admin")
        assert conn.exec_driver_sql("DELETE FROM sessions WHERE user_id=1").rowcount == 0
        conn.exec_driver_sql("""UPDATE users SET restrictions='["ban"]' WHERE id=1""")
        assert conn.exec_driver_sql("DELETE FROM sessions WHERE user_id=1").rowcount == 1
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_admin")
        conn.exec_driver_sql("INSERT INTO memes (sha256,extension,width,height,file_size) "
                             "VALUES (repeat('a',64),'png',1,1,50)")
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "pg_0020"
        assert conn.exec_driver_sql(QUEUE_COUNTS).one() == (1, 0)
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_migrate")
        conn.exec_driver_sql("INSERT INTO visitors (visitor_hash) VALUES (repeat('a',64))")
        conn.exec_driver_sql("INSERT INTO visitor_likes (visitor_hash,meme_id) VALUES (repeat('a',64),1)")
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_admin")
        assert conn.exec_driver_sql("SELECT EXISTS (SELECT meme_id FROM visitor_likes WHERE meme_id=1)").scalar_one()
        check_admin_denials(conn)
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_publisher")
        assert conn.exec_driver_sql("SELECT count(*) FROM naiwa_ops.publish").scalar_one() == 1
        conn.exec_driver_sql("UPDATE naiwa_ops.publish SET staged=true, queued_at=now() - interval '16 minutes'")
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_admin")
        assert conn.exec_driver_sql(QUEUE_COUNTS).one() == (1, 1)
        conn.exec_driver_sql("UPDATE memes SET review_pending=true, deleted_at=now()")
        assert conn.exec_driver_sql("SELECT count(meme_id) FROM visitor_likes WHERE meme_id=1").scalar_one() == 1
        assert conn.exec_driver_sql(QUEUE_COUNTS).one() == (0, 0)
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_publisher")
        assert not conn.exec_driver_sql("SELECT id FROM memes").first()
        assert not conn.exec_driver_sql("SELECT * FROM naiwa_ops.publish").first()
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_backup")
        assert conn.exec_driver_sql("SELECT review_pending FROM memes").scalar_one()

    script("04_migration_likes_rollback.sql")
    with engine.connect() as conn:
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_admin")
        assert_denied(conn, "DELETE FROM public.memes WHERE id=1")
        assert not conn.exec_driver_sql(
            "SELECT has_any_column_privilege('public.visitor_likes','SELECT')"
        ).scalar_one()
        assert_denied(conn, "SELECT meme_id FROM public.visitor_likes")
        conn.exec_driver_sql("SET LOCAL ROLE naiwa_backup")
        assert conn.exec_driver_sql(
            "SELECT visitor_hash, meme_id FROM public.visitor_likes"
        ).one() == ("a" * 64, 1)
    script("04_migration_likes.sql")
    check_preflight(engine)


def main():
    password = secrets.token_hex(24)
    container = subprocess.check_output(
        ["docker", "run", "--pull=never", "--rm", "-d", "-p", "127.0.0.1::5432",
         "-e", "POSTGRES_PASSWORD", "postgres:17"],
        env={**os.environ, "POSTGRES_PASSWORD": password}, text=True,
    ).strip()
    try:
        address = subprocess.check_output(["docker", "port", container, "5432/tcp"], text=True).strip()
        host, port = address.rsplit(":", 1)
        if host != "127.0.0.1":
            raise RuntimeError("临时库未绑定本机回环地址")
        for _ in range(60):
            if subprocess.run(["docker", "exec", container, "pg_isready", "-h", host, "-U", "postgres"],
                              capture_output=True).returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("临时库启动失败")
        url = URL.create("postgresql+psycopg", "postgres", password, host, int(port), "postgres")
        engine = create_engine(url)
        try:
            check(engine)
            docker = ["docker", "exec", container]
            subprocess.run([*docker, "pg_dump", "-U", "naiwa_backup", "-Fc", "--no-owner",
                            "--no-privileges", "--enable-row-security", "--schema=public",
                            "--schema=naiwa_ops", "-f", "/tmp/check.dump", "postgres"], check=True)
            subprocess.run([*docker, "createdb", "-U", "postgres", "recovery"], check=True)
            subprocess.run([*docker, "psql", "-U", "postgres", "-d", "recovery", "-c",
                            "DROP SCHEMA public"], check=True, stdout=subprocess.DEVNULL)
            subprocess.run([*docker, "pg_restore", "-U", "postgres", "--exit-on-error",
                            "--no-owner", "--no-privileges", "-d", "recovery", "/tmp/check.dump"], check=True)
            recovered = create_engine(url.set(database="recovery"))
            try:
                with recovered.connect() as conn:
                    assert conn.exec_driver_sql("SELECT review_pending FROM memes").scalar_one()
                    assert conn.exec_driver_sql("SELECT meme_id FROM visitor_likes").scalar_one() == 1
                    assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "pg_0020"
                    assert conn.exec_driver_sql("SELECT count(*) FROM naiwa_ops.revision").scalar_one() == 1
            finally:
                recovered.dispose()
        finally:
            engine.dispose()
        print("迁移、角色、RLS、版本更新、发布队列、复审、空 schema 回滚和备份恢复验证通过")
    finally:
        subprocess.run(["docker", "stop", "--time", "5", container], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
