"""Crash a private rollback worker after link(2), before unlink(2)."""
import errno
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest
from sqlalchemy import URL, create_engine, select
from sqlalchemy.orm import Session

from app import database
from app.models import ArchiveItem
from tests.cloud_support.gallery import local_postgres as local_postgres, project as project
from scripts import migration_batch as batch
from scripts.backup_bundle import checksum
from tests.test_migration import snapshot
from tests.test_migration_batch import mixed as mixed
from tests.test_migration_import import libraries as libraries

TIMEOUT = 30
pytestmark = pytest.mark.skipif(os.name != "posix" or not hasattr(os, "link"), reason="requires POSIX hard links")


@pytest.fixture
def tmp_path(tmp_path):
    # Remove the shared migration fixtures' files even when the worker fails.
    with TemporaryDirectory(dir=tmp_path) as folder:
        yield Path(folder)


def check_links(root):
    probe = root / "probe"
    probe.touch()
    try:
        os.link(probe, root / "link", follow_symlinks=False)
    except (NotImplementedError, OSError) as exc:
        unsupported = (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV)
        if isinstance(exc, OSError) and exc.errno not in unsupported:
            raise
        pytest.skip("temporary filesystem does not support hard links")
    assert probe.samefile(root / "link")


def pg_schema(engine, home):
    host = Path(engine.url.host or "")
    if not host.is_absolute() or host.stat().st_mode & 0o077 or not (host / f".s.PGSQL.{engine.url.port}").is_socket():
        raise RuntimeError("Expected the fixture's private PostgreSQL socket")
    with engine.connect() as conn:
        scope = conn.exec_driver_sql(
            "SELECT current_schema(), current_database(), current_user, session_user, "
            "inet_server_addr() IS NULL, current_setting('listen_addresses'), "
            "current_setting('unix_socket_directories'), current_setting('data_directory')"
        ).one()
    if scope[1:] != ("postgres", "drill", "drill", True, "", str(host), str(home / "cluster")):
        raise RuntimeError("Unexpected PostgreSQL cluster or role")
    return scope[0]


@pytest.fixture
def imported(project, request, monkeypatch):
    check_links(project)
    monkeypatch.setenv("HOME", str(project))
    for key in tuple(os.environ):
        if key.startswith(("PG", "NAIWA_")) and key not in ("PGPASSFILE", "NAIWA_TEST_POSTGRES"):
            monkeypatch.delenv(key)
    if os.getenv("NAIWA_TEST_POSTGRES") == "1":
        server = request.getfixturevalue("local_postgres")
        try:
            if server.url != database.database_url() or pg_schema(server, project) != "public":
                raise RuntimeError("Expected the private PostgreSQL instance")
        finally:
            server.dispose()
    # Resolve libraries only after the private server has replaced any outer test URL.
    return request.getfixturevalue("mixed")


def worker(fd, package, report, target, name, token, host="", port="", schema=""):
    """Run in a fresh interpreter with a new connection to the parent's test database."""
    home = database.PROJECT = Path.cwd()
    source = Path(target) / "inbox" / name
    saved = Path(report).parent / "rollback" / name
    if host:
        if not re.fullmatch(r"naiwa_test_[0-9a-f]{32}", schema):
            raise RuntimeError("Expected the destination test schema")
        url = URL.create("postgresql+psycopg", host=host, port=int(port), username="drill", database="postgres")
        engine = create_engine(url, connect_args={"connect_timeout": 5, "options": f"-csearch_path={schema}"})
    else:
        engine = database.fixture_database(Path(target) / "media")
    try:
        if host and pg_schema(engine, home) != schema:
            raise RuntimeError("Worker did not select the destination schema")
        with socket.socket(fileno=int(fd)) as channel:
            channel.settimeout(TIMEOUT)

            def stop(event, args):
                if event == "os.remove" and args[0] == str(source) and source.samefile(saved):
                    channel.sendall(b"L")
                    channel.recv(1)
                    raise RuntimeError("Parent disconnected before terminating the worker")

            sys.addaudithook(stop)
            batch.run(Path(package), Path(report), Path(target), engine, rollback=True, confirm=token)
            raise RuntimeError("Rollback missed the intended interruption")
    finally:
        engine.dispose()


def interrupt(home, scenario, source, token):
    package, report, target, engine = scenario
    connection = []
    if engine.name == "postgresql":
        connection = [engine.url.host, str(engine.url.port), pg_schema(engine, home)]
    code = ("import sys; sys.path.insert(0, sys.argv[1]); "
            "from tests.test_cloud_batch_interruption import worker; worker(*sys.argv[2:])")
    env = dict(HOME=str(home), TMPDIR=str(home), PATH=os.defpath, PGPASSFILE=str(home / "unused.pgpass"))
    reader, writer = socket.socketpair()
    with reader, writer:
        reader.settimeout(TIMEOUT)
        fd = writer.fileno()
        args = [sys.executable, "-I", "-B", "-c", code, str(Path(__file__).resolve().parents[1]),
                str(fd), str(package), str(report), str(target), source.name, token, *connection]
        process = subprocess.Popen(args, cwd=home, env=env, pass_fds=(fd,), stdin=subprocess.DEVNULL)
        try:
            writer.close()
            if reader.recv(1) != b"L":
                raise AssertionError("Worker exited before creating the hard link")
            if not source.samefile(report.parent / "rollback" / source.name):
                raise AssertionError("Expected two names for one waiting file")
            process.kill()
            status = process.wait(timeout=TIMEOUT)
            assert status == -signal.SIGKILL
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=TIMEOUT)


def state(target, engine):
    rows, files = snapshot(target, engine)
    # SQLite can recover a hot journal. Compare its logical rows, not physical DB files.
    return rows, {path: value for path, value in files.items()
                  if path.parent != target / "media" or not path.name.startswith("fixture.sqlite3")}


def test_retry_after_link_before_unlink(project, imported):
    package, report, target, engine = imported
    inbox, backup = target / "inbox", report.parent / "rollback"
    before, files = state(target, engine)
    preview = batch.run(*imported, rollback=True)
    assert preview["ok"] and preview["trustedBatch"] and preview["withdrawIds"] == [2]
    first, second = preview["quarantine"]
    assert {first, second} == {path.name for path in inbox.glob("*.png")}
    assert preview["reportSha256"] == checksum(report)
    interrupt(project, imported, inbox / first, preview["reportSha256"])

    assert (inbox / first).samefile(backup / first)
    assert (inbox / second).exists() and not (backup / second).exists()
    assert not (backup / "completed.json").exists()
    assert checksum(backup / "package.zip") == checksum(package)
    assert checksum(backup / "result.json") == preview["reportSha256"]
    intent = (backup / "intent.json").read_bytes()
    assert json.loads(intent)["reportSha256"] == preview["reportSha256"]
    interrupted = state(target, engine)
    assert interrupted[0] == before
    retry = batch.run(*imported, rollback=True)
    assert retry == preview and state(target, engine) == interrupted

    result = batch.run(*imported, rollback=True, confirm=retry["reportSha256"])
    assert result["ok"] and result["counts"] == {"rolled_back": 3, "skipped": 1}
    assert result["withdrawIds"] == [2] and result["quarantine"] == [first, second]
    assert result["packageSha256"] == checksum(package) and result["reportSha256"] == checksum(report)
    assert result["items"] == [
        {**item, "verification": "skipped" if item["status"] == "conflict" else "rolled_back"}
        for item in preview["items"]
    ]
    assert json.loads((backup / "completed.json").read_bytes()) == result
    assert (backup / "intent.json").read_bytes() == intent
    with Session(engine) as db:
        assert db.get_one(ArchiveItem, 2).deleted_at is not None
        assert list(db.scalars(select(ArchiveItem.id).where(ArchiveItem.visible()))) == [1]
    assert batch.run(*imported)["counts"] == result["counts"]

    after = state(target, engine)
    for name in (first, second):
        files[backup / name] = files.pop(inbox / name)
        assert (backup / name).stat().st_nlink == 1
    actual = after[1].copy()
    for name in ("package.zip", "result.json", "intent.json", "completed.json"):
        actual.pop(backup / name)
    assert actual == files
    replay = batch.run(*imported, rollback=True, confirm=retry["reportSha256"])
    assert replay["ok"] and replay["counts"] == result["counts"]
    assert replay["withdrawIds"] == [] and replay["quarantine"] == []
    assert state(target, engine) == after
