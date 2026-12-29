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

from app.database import check_runtime_role
from app.main import create_app
from app.models import Avatar
from app.services.ingest import Metadata, _store_approved as ingest
from scripts import db_status
from scripts.export_contract import DOCS
from tests.auth_helpers import PASSWORD, signup
from tests.test_live_api import client

BACKEND = Path(__file__).resolve().parents[1]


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
            """).scalar_one()

        media = tmp_path / "media"
        monkeypatch.setattr(db_status, "database", lambda: runtime)
        monkeypatch.setattr(db_status, "storage_root", lambda: media)
        db_status.main()
        ingest((DOCS / "mock/images/1.jpg").read_bytes(), Metadata(tag=["笑"]), media, owner)
        with Session(owner) as db, db.begin():
            db.add(Avatar(name="默认", filename="avatar.png"))

        async def lifecycle():
            app = create_app(media, engine=runtime)
            async with app.router.lifespan_context(app), client(app) as api:
                who = await signup(api, avatar_id=1)
                named = await api.patch("me", json={"login_name": "Archive_22", "current_password": PASSWORD})
                assert named.status_code == 200 and named.json()["data"]["login_name"] == "archive_22"
                assert (await api.get("memes?q=笑&mode=text")).json()["total"] == 1
                assert (await api.patch("me", json={"username": "新昵称"})).status_code == 200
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
