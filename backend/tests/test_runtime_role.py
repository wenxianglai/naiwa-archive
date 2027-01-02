"""Exercise fresh roles only in a disposable cluster with no network listener."""
import asyncio
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session

from app.database import check_runtime_role, check_schema
from app.main import create_app
from app.models import Avatar
from app.services.ingest import Metadata, ingest
from scripts import db_status
from scripts.export_contract import DOCS
from tests.auth_helpers import PASSWORD, signup
from tests.stores import store
from tests.test_live_api import client

BACKEND = Path(__file__).resolve().parents[1]


def test_schema_rejects_incomplete_review_migration(tmp_path):
    with store(tmp_path) as engine:
        check_schema(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE comments RENAME COLUMN reason TO old_reason")
        with pytest.raises(RuntimeError, match="alembic"):
            check_schema(engine)
        with pytest.raises(RuntimeError, match="alembic"):
            check_schema(engine, restore_revision="pg_0017")
        check_schema(engine, restore_revision="pg_0011")


def test_runtime_role(tmp_path, monkeypatch):
    if os.name != "posix" or os.getenv("NAIWA_TEST_POSTGRES") != "1":
        pytest.skip("requires PostgreSQL server tools and NAIWA_TEST_POSTGRES=1")
    binary = Path("/Library/PostgreSQL/18/bin")
    if not (binary / "initdb").is_file() and shutil.which("pg_config"):
        binary = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    if not (binary / "initdb").is_file():
        pytest.skip("local server tools unavailable")
    monkeypatch.setenv("NAIWA_REQUIRE_RUNTIME_ROLE", "1")
    with TemporaryDirectory(dir="/tmp") as private, ExitStack() as stack:
        socket = Path(private).resolve()
        cluster = tmp_path / "pg"
        subprocess.run([str(binary / "initdb"), "-D", str(cluster), "-U", "fixture",
                        "--encoding=UTF8", "--locale=C", "--auth-local=trust", "--auth-host=reject"], check=True)
        ctl = [str(binary / "pg_ctl"), "-w", "-D", str(cluster)]
        subprocess.run([*ctl, "-l", str(tmp_path / "postgres.log"), "-o",
                        f"-c listen_addresses='' -c unix_socket_directories='{socket}' -p 55496", "start"], check=True)
        stack.callback(subprocess.run, [*ctl, "-m", "fast", "stop"], check=True)

        def connect(role):
            url = URL.create("postgresql+psycopg", username=role, host=str(socket), port=55496, database="postgres")
            engine = create_engine(url)
            stack.callback(engine.dispose)
            return engine

        def script(engine, filename):
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.exec_driver_sql((BACKEND / "sql" / filename).read_text(encoding="utf-8"))

        script(connect("fixture"), "01_roles.sql")
        owner = connect("naiwa_migration")
        with owner.connect() as conn:
            config = Config(str(BACKEND / "alembic.ini"))
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
        runtime = connect("naiwa_runtime")
        for engine in (owner, runtime):
            with pytest.raises(RuntimeError, match="naiwa_runtime"):
                check_runtime_role(engine)
        script(owner, "02_runtime_grants.sql")
        check_runtime_role(runtime)
        with owner.begin() as conn:
            conn.exec_driver_sql("REVOKE UPDATE (attempts) ON public.auth_throttles FROM naiwa_runtime")
        with pytest.raises(RuntimeError, match="naiwa_runtime"):
            check_runtime_role(runtime)
        script(owner, "02_runtime_grants.sql")
        with owner.begin() as conn:
            conn.exec_driver_sql("REVOKE USAGE ON SEQUENCE public.notifications_id_seq FROM naiwa_runtime")
        with pytest.raises(RuntimeError, match="naiwa_runtime"):
            check_runtime_role(runtime)
        script(owner, "02_runtime_grants.sql")
        check_runtime_role(runtime)
        with runtime.connect() as conn:
            assert conn.exec_driver_sql("""
                SELECT NOT has_schema_privilege('public', 'CREATE')
                   AND NOT has_table_privilege('public.memes', 'DELETE, INSERT, TRUNCATE')
                   AND NOT has_column_privilege('public.users', 'role', 'UPDATE')
                   AND NOT has_column_privilege('public.memes', 'name', 'UPDATE')
                   AND NOT has_table_privilege('public.tags', 'UPDATE, DELETE, INSERT')
                   AND NOT has_table_privilege('public.auth_throttles', 'TRUNCATE')
                   AND NOT has_column_privilege('public.auth_throttles', 'bucket_hash', 'UPDATE')
                   AND NOT has_table_privilege('public.alembic_version', 'UPDATE, INSERT, DELETE')
                   AND NOT has_column_privilege('public.comments', 'status', 'UPDATE')
                   AND NOT has_column_privilege('public.submissions', 'status', 'UPDATE')
                   AND NOT has_column_privilege('public.submissions', 'payload', 'SELECT')
                   AND NOT has_column_privilege('public.notifications', 'user_id', 'UPDATE')
            """).scalar_one()

        media = tmp_path / "media"
        monkeypatch.setattr(db_status, "database", lambda: runtime)
        monkeypatch.setattr(db_status, "storage_root", lambda: media)
        db_status.main()
        ingest((DOCS / "mock/images/1.jpg").read_bytes(), Metadata(tag=["笑"]), media, owner)
        with Session(owner) as db, db.begin():
            db.add(Avatar(name="默认", filename="avatar.png", is_active=True))

        async def lifecycle():
            app = create_app(media, engine=runtime)
            async with app.router.lifespan_context(app), client(app) as api:
                who = await signup(api, avatar_id=1)
                named = await api.patch("me", json={"login_name": "Archive_22", "current_password": PASSWORD})
                assert named.status_code == 200 and named.json()["data"]["login_name"] == "archive_22"
                assert (await api.get("memes?q=笑&mode=text")).json()["total"] == 1
                profile = {"username": "新昵称", "bio": "收藏笑脸", "profile_public": True, "likes_public": True}
                assert (await api.patch("me", json=profile)).status_code == 200
                assert (await api.get("users/1")).json()["profile"]["bio"] == "收藏笑脸"
                upload = await api.post("me/submissions", content=(DOCS / "mock/images/2.png").read_bytes(),
                                        headers={"Content-Type": "application/octet-stream"})
                assert upload.status_code == 200 and upload.json()["status"] == "pending"
                assert (await api.get("me/submissions")).json()["data"][0]["id"] == upload.json()["id"]
                sent = await api.post("memes/1/comments", json={"text": "喜欢这张"})
                assert sent.status_code == 200 and sent.json()["status"] == "pending"
                with owner.begin() as conn:
                    conn.exec_driver_sql("UPDATE comments SET status = 'approved' WHERE id = 1")
                async with client(app) as reader:
                    await signup(reader)
                    vote = await reader.put("comments/1/vote", json={"choice": "up"})
                    assert vote.json()["likes"] == 1
                    inbox = (await api.get("me/notifications?category=all")).json()
                    assert inbox["unread"] == 1
                    assert (await api.post("me/notifications/read", json={"id": inbox["data"][0]["id"]})).is_success
                    assert (await api.get("me/notifications?category=all")).json()["unread"] == 0
                    assert (await reader.put("comments/1/vote", json={"choice": "down"})).json()["likes"] == 0
                assert (await api.put("memes/1/like")).json()["data"]["likes"] == 1
                assert (await api.get("me/likes")).json()["total"] == 1
                assert (await api.delete("memes/1/like")).json()["data"]["likes"] == 0
                assert (await api.post("auth/logout")).status_code == 200
                credentials = {"user_id": who["data"]["id"], "password": PASSWORD}
                assert (await api.post("auth/login", json={"login_name": "Archive_22", "password": PASSWORD})).status_code == 200
                assert (await api.post("me/logout-all")).status_code == 200
                assert (await api.get("me")).status_code == 401
                assert (await api.post("auth/login", json=credentials)).status_code == 200
                assert (await api.put("memes/1/like")).status_code == 200
                assert (await api.request("DELETE", "me", json={"current_password": PASSWORD})).status_code == 200
                assert (await api.get("me")).status_code == 401
                assert (await api.get("memes/1")).json()["data"]["likes"] == 0

        asyncio.run(lifecycle())
