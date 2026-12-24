"""First-time setup for the existing local server. Never save the administrator password."""
from getpass import getpass
import os
from pathlib import Path
from secrets import token_urlsafe
import sys

from dotenv import dotenv_values
import psycopg
from psycopg import sql

ENV = Path(__file__).resolve().parents[2] / ".env"
HOST = "127.0.0.1"
PORT = 5432
ROLE = "naiwa_app"
DB = "naiwa_archive"


def connect(user, password, database):
    return psycopg.connect(host=HOST, port=PORT, user=user, dbname=database,
                           password=password, connect_timeout=5, autocommit=True)


def setup():
    config = dotenv_values(ENV, interpolate=False)
    password = config.get("NAIWA_DB_PASSWORD")
    if ENV.exists() and (not password or any(
        config.get("NAIWA_DB_" + k, v) != v for k, v in
        dict(HOST=HOST, PORT=str(PORT), USER=ROLE, NAME=DB).items()
    )):
        raise ValueError("已有其他 .env 配置，未覆盖。请按 docs/POSTGRES.md 手动配置。")
    if password:
        try:
            with connect(ROLE, password, DB):
                return
        except psycopg.OperationalError:
            pass
    if not sys.stdin.isatty():
        raise ValueError("请在 VS Code Integrated Terminal 交互运行。")
    secret = getpass("本机 PostgreSQL 的 postgres 密码（输入不显示，回车确认）：")
    with connect("postgres", secret, "postgres") as admin:
        role = admin.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (ROLE,)).fetchone()
        db = admin.execute("SELECT 1 FROM pg_database WHERE datname=%s", (DB,)).fetchone()
        if db or (role and not password):
            raise ValueError("已有同名 database 或 role，未修改。请检查 .env 和 pgAdmin。")
        if not password:
            password = token_urlsafe(32)
            with os.fdopen(os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as env:
                env.write(f"NAIWA_DB_HOST={HOST}\nNAIWA_DB_PORT={PORT}\nNAIWA_DB_NAME={DB}\n"
                          f"NAIWA_DB_USER={ROLE}\nNAIWA_DB_PASSWORD={password}\n")
        if role:
            with connect(ROLE, password, "postgres"):
                pass
        else:
            verifier = admin.pgconn.encrypt_password(password.encode(), ROLE.encode(), b"scram-sha-256")
            admin.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}")
                          .format(sql.Identifier(ROLE), sql.Literal(verifier.decode())))
        admin.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0 ENCODING 'UTF8'")
                      .format(sql.Identifier(DB), sql.Identifier(ROLE)))
    with connect(ROLE, password, DB):
        pass


if __name__ == "__main__":
    try:
        setup()
    except (psycopg.Error, OSError, ValueError) as exc:
        sys.exit(f"初始化未完成：{exc}")
    print("已连接 naiwa_app @ 127.0.0.1:5432 / naiwa_archive。下一步运行 Naiwa: Migrate Database。")
