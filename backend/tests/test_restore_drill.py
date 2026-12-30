"""No tests in this module connect to the configured archive or restore over existing data."""
import asyncio
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import create_engine, text, URL
from sqlalchemy.orm import Session

from admin.merges import Manual, ManualCommit, merge
from admin.server import create_app
from app.database import check_schema, database, database_url
from app.models import ArchiveItem, User, UserLike
from app.services.ingest import Metadata, ingest
from scripts import backup, backup_bundle as bundle, restore_drill as drill
from tests.test_ingest import sample

TARGET = "naiwa_restore_example"


@pytest.fixture()
def project(tmp_path, monkeypatch):
    for module in (backup, drill):
        monkeypatch.setattr(module, "PROJECT", tmp_path)
    monkeypatch.setattr(backup, "BACKUPS", tmp_path / "storage/backups")
    monkeypatch.setenv("NAIWA_STORAGE", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    inbox = tmp_path / "inbox"
    (inbox / "退回/太模糊").mkdir(parents=True)
    (inbox / "退回/太模糊/一.png").write_bytes(sample((11, 22)))
    (inbox / "一.png").write_bytes(sample())
    (inbox / "二.png").write_bytes(sample())
    return tmp_path


def save(root, drafts=None, full=False):
    return backup.snapshot(preview=False, inbox_only=not full, output=root / "backups", drafts=drafts)


def edit_manifest(folder, edit):
    info = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    edit(info)
    bundle.write_json(folder / "manifest.json", info)
    sums, _ = bundle.inventory(folder)
    bundle.write_json(folder / "checksums.json", sums)


def test_inbox_roundtrip_offline(project):
    with patch.object(drill, "database_url", side_effect=AssertionError):
        folder = save(project)
        report = drill.run(folder, TARGET, restore=True)
        dest = drill.destination(folder, TARGET)
        assert report["status"] == "warning" and report["drafts"] is None
        assert report["counts"] == {"accepted": 0, "waiting": 1, "rejected": 1}
        assert drill.run(folder, TARGET, restore=False) == report
        assert (dest / "data/inbox/二.png").read_bytes() == sample()
        assert (dest / "data/inbox/退回/太模糊/一.png").is_file()
        with pytest.raises(ValueError, match="已存在"):
            drill.run(folder, TARGET, restore=True)
        other = save(project)
        with pytest.raises(ValueError, match="批次"):
            drill.run(other, TARGET, restore=False)
        (dest / "data/inbox/二.png").write_bytes(b"bad")
        with pytest.raises(ValueError, match="校验不一致"):
            drill.run(folder, TARGET, restore=False)
        assert (folder / "inbox/二.png").read_bytes() == sample()


@pytest.mark.parametrize("name", ["naiwa_archive", "naiwa_restore_../live", "naiwa_restore_", "naiwa_restore_a-b"])
def test_invalid_target(project, name):
    with pytest.raises(ValueError, match="隔离目标"):
        drill.run(save(project), name, restore=True)


def test_overlap_and_interruption(project, monkeypatch):
    folder = save(project)
    target = drill.destination(folder, TARGET)
    monkeypatch.setenv("NAIWA_STORAGE", str(target / "data"))
    with pytest.raises(ValueError, match="互相包含"):
        drill.run(folder, TARGET, restore=True)
    monkeypatch.setenv("NAIWA_STORAGE", str(project / "media"))
    with patch.object(bundle, "copy_source", side_effect=KeyboardInterrupt), pytest.raises(KeyboardInterrupt):
        drill.run(folder, TARGET, restore=True)
    assert not (target / "completed.json").exists()
    with pytest.raises(ValueError, match="中断"):
        drill.run(folder, TARGET, restore=False)
    with pytest.raises(ValueError, match="已存在"):
        drill.run(folder, TARGET, restore=True)


def test_checksum_is_not_a_drill(project):
    folder = save(project)
    edit_manifest(folder, lambda info: info["verification"]["counts"].update(waiting=999))
    backup.verify(folder)
    result = drill.run(folder, TARGET, restore=True)
    assert result["status"] == "blocked" and result["errors"] == ["counts.waiting"]
    assert not (drill.destination(folder, TARGET) / "completed.json").exists()
    edit_manifest(folder, lambda info: info.pop("verification"))
    old = drill.run(folder, TARGET + "2", restore=True)
    assert any("同批次" in warning for warning in old["warnings"])
    edit_manifest(folder, lambda info: info.update(files=0))
    with pytest.raises(ValueError, match="文件数"):
        drill.run(folder, TARGET + "3", restore=True)


@pytest.mark.parametrize("host,name", [("example.invalid", "other"), ("127.0.0.1", TARGET)])
def test_remote_or_current_database_refused(host, name):
    url = URL.create("postgresql", host=host, database=name)
    with patch.object(drill, "database_url", return_value=url), patch.object(drill, "create_engine") as create:
        with pytest.raises(ValueError), drill.isolated(TARGET, True, True):
            pytest.fail("reached target")
        create.assert_not_called()


def test_draft_import_in_separate_process(project):
    if not shutil.which("bun") or not (Path(__file__).resolve().parents[2] / "frontend/node_modules/react").exists():
        pytest.skip("Bun and frontend dependencies required")
    drafts = project / "drafts.json"
    records = [dict(digest=sha256(raw).hexdigest(), name=None, tag=["标签"], series="合集", editedAt=335)
               for raw in (sample(), sample((11, 22)), sample((200, 120)))]
    bundle.write_json(drafts, dict(format="naiwa.drafts", version=1, exportedAt=datetime.now(timezone.utc).isoformat(),
                                   records=records))
    folder = save(project, drafts)
    report = drill.run(folder, TARGET, restore=True)
    assert report["drafts"] == {"restored": 1, "missing": 1, "decided": 1}
    assert report["status"] == "warning" and "标签" not in json.dumps(report, ensure_ascii=False)


@pytest.fixture()
def local_postgres(project, monkeypatch, request):
    """Use an independent cluster, never create databases in the developer's cluster."""
    if os.name != "posix" or os.getenv("NAIWA_TEST_POSTGRES") != "1":
        pytest.skip("private PostgreSQL cluster requires POSIX and NAIWA_TEST_POSTGRES=1")
    binary = Path("/Library/PostgreSQL/18/bin")
    if not (binary / "initdb").exists() and shutil.which("pg_config"):
        binary = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    if not (binary / "initdb").exists():
        pytest.skip("local server tools unavailable")
    monkeypatch.setenv("PATH", str(binary) + os.pathsep + os.environ["PATH"])
    with TemporaryDirectory(dir="/tmp") as private:
        socket = Path(private).resolve()
        for key, value in dict(HOST=str(socket), USER="drill", NAME="postgres", PASSWORD="", PORT="55496").items():
            monkeypatch.setenv("NAIWA_DB_" + key, value)
        assert database_url().host == str(socket)
        cluster = project / "cluster"
        subprocess.run(["initdb", "-D", str(cluster), "-U", "drill", "--locale=C", "--encoding=UTF8",
                        "--auth-local=trust", "--auth-host=reject"], check=True)
        ctl = ["pg_ctl", "-D", str(cluster), "-w"]
        subprocess.run([*ctl, "-l", str(project / "pg.log"), "-o",
                        f"-c listen_addresses='' -c unix_socket_directories='{socket}' -p 55496", "start"], check=True)
        try:
            engine = database()
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.exec_driver_sql("CREATE DATABASE naiwa_restore_example")
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            command.upgrade(config, getattr(request, "param", "head"))
            yield engine
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


@pytest.mark.parametrize("local_postgres", ["pg_0008"], indirect=True)
def test_full_restore_pg_0008(project, local_postgres):
    with pytest.raises(RuntimeError, match="Migrate Database"):
        check_schema(local_postgres)
    folder = save(project, full=True)
    baseline = json.loads((folder / "manifest.json").read_bytes())["verification"]
    assert baseline["version"] == 1 and "auth_throttles" not in baseline["counts"]
    result = drill.run(folder, TARGET, restore=True, trusted=True)
    assert not result["errors"] and result["revision"] == "pg_0008"
    assert drill.run(folder, TARGET, restore=False) == result


@pytest.mark.parametrize("local_postgres", ["pg_0009"], indirect=True)
def test_full_restore_pg_0009(project, local_postgres):
    with local_postgres.begin() as db:
        db.exec_driver_sql("INSERT INTO auth_throttles (bucket_hash, attempts, expires_at) "
                           "VALUES (repeat('b', 64), 2, now() + interval '1 minute')")
    folder = save(project, full=True)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    baseline = manifest["verification"]
    assert baseline["version"] == 2 and len(baseline["fingerprints"]) == 16
    assert {"users", "sessions", "auth_throttles"} <= baseline["fingerprints"].keys()
    result = drill.run(folder, TARGET, restore=True, trusted=True)
    assert result["revision"] == "pg_0009" and not result["errors"]
    assert result["counts"]["auth_throttles"] == 1
    assert "b" * 64 not in json.dumps([manifest, result])
    assert drill.run(folder, TARGET, restore=False) == result
    target = create_engine(database_url().set(database=TARGET))
    try:
        with target.begin() as db:
            db.exec_driver_sql("UPDATE auth_throttles SET attempts = 3")
        errors = drill.run(folder, TARGET, restore=False)["errors"]
        assert errors == ["fingerprints.auth_throttles"]
        with target.begin() as db:
            db.exec_driver_sql("DELETE FROM auth_throttles")
        assert "counts.auth_throttles" in drill.run(folder, TARGET, restore=False)["errors"]
    finally:
        target.dispose()


def test_full_restore_sequence_metadata_merge_and_likes(project, local_postgres):
    source = local_postgres
    media = project / "media"
    ingest(sample((90, 40)), Metadata(tag=["标签"]), media, source)
    ingest(sample((911, 80)), Metadata(series="合集"), media, source, previous=sample((90, 80)))
    ingest(sample((71, 49)), Metadata(), media, source)
    options = Manual(ids=[1, 2], target_id=1, media_id=2)
    revision = merge(media, source, options)["revision"]
    merge(media, source, ManualCommit(**options.model_dump(exclude_unset=True), revision=revision, operation_id="example"))
    with Session(source) as db, db.begin():
        db.add(User(username="private", login_name="private", password_hash="secret", custom_avatar="a" * 32))
        db.flush()
        db.add(UserLike(user_id=1, meme_id=1))
        db.get_one(ArchiveItem, 1).likes = 1
        db.get_one(ArchiveItem, 3).deleted_at = datetime.now(timezone.utc)
    avatar = media / "user_avatars" / ("1-" + "a" * 32 + ".png")
    avatar.parent.mkdir()
    avatar.write_bytes(sample((256, 256)))
    folder = save(project, full=True)
    with pytest.raises(ValueError, match="trusted"):
        drill.run(folder, TARGET, restore=True)
    result = drill.run(folder, TARGET, restore=True, trusted=True)
    assert result["errors"] == [] and result["media"]["history"] == 1
    assert result["media"]["avatars"] == 1
    assert result["counts"]["users"] == result["counts"]["likes"] == 1
    assert result["counts"]["published"] == result["counts"]["merged"] == result["counts"]["deleted"] == 1
    assert "private" not in json.dumps(result) and "secret" not in json.dumps(result)
    assert drill.run(folder, TARGET, restore=False) == result
    with pytest.raises(ValueError, match="已有对象"):
        drill.run(folder, TARGET, restore=True, trusted=True)
    target = create_engine(database_url().set(database=TARGET))
    with target.begin() as conn:
        conn.exec_driver_sql("SELECT setval('memes_id_seq', 1, false)")
        conn.exec_driver_sql("UPDATE tags SET name='different' WHERE id=1")
        conn.exec_driver_sql("UPDATE memes SET likes=2 WHERE id=1")
        conn.exec_driver_sql("UPDATE users SET login_name='changed' WHERE id=1")
    errors = drill.run(folder, TARGET, restore=False)["errors"]
    assert {"sequence.memes", "fingerprints.tags", "fingerprints.users", "likes"} <= set(errors)
    with source.connect() as conn:
        assert conn.exec_driver_sql("SELECT likes FROM memes WHERE id=1").scalar_one() == 1
    target.dispose()
    source.dispose()


@pytest.mark.parametrize("local_postgres", ["pg_0011"], indirect=True)
def test_full_restore_pg_0011(project, local_postgres):
    with local_postgres.begin() as db:
        db.exec_driver_sql("INSERT INTO users (username, login_name, password_hash, custom_avatar) "
                           "VALUES ('private', 'private', 'private', repeat('a', 32))")
    avatar = project / "media/user_avatars" / ("1-" + "a" * 32 + ".png")
    avatar.parent.mkdir()
    avatar.write_bytes(sample((256, 256)))
    folder = save(project, full=True)
    result = drill.run(folder, TARGET, restore=True, trusted=True)
    assert not result["errors"] and result["revision"] == "pg_0011"
    assert result["media"]["avatars"] == 1
    assert drill.run(folder, TARGET, restore=False) == result


@pytest.mark.parametrize("local_postgres", ["pg_0017"], indirect=True)
def test_full_restore_pg_0017(project, local_postgres):
    raw = sample((90, 40))
    original = project / "media/original/1.png"
    original.parent.mkdir()
    original.write_bytes(raw)
    with local_postgres.begin() as db:
        revision = db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
        db.execute(text("INSERT INTO memes (width, height, file_size, extension, sha256) "
                        "VALUES (90, 40, :size, 'png', :digest)"),
                   {"size": len(raw), "digest": sha256(raw).hexdigest()})
        db.exec_driver_sql("INSERT INTO users (username, password_hash, custom_avatar) "
                           "VALUES ('private', 'private', repeat('a', 32))")
        db.exec_driver_sql("INSERT INTO auth_throttles (bucket_hash, attempts, expires_at) "
                           "VALUES ('private', 2, now())")
        db.exec_driver_sql("INSERT INTO submissions (user_id, status, source_digest, digest, width, height, "
                           "reviewed_at, meme_id) SELECT 1, 'accepted', sha256, sha256, width, height, now(), id "
                           "FROM memes")
        db.exec_driver_sql("INSERT INTO comments (meme_id, user_id, text, status) VALUES (1, 1, 'private', 'approved')")
        db.exec_driver_sql("INSERT INTO comment_votes (comment_id, user_id, choice) VALUES (1, 1, 'up')")
        db.exec_driver_sql("INSERT INTO notifications (user_id, review_comment_id) VALUES (1, 1)")
    avatar = project / "media/user_avatars" / ("1-" + "a" * 32 + ".png")
    avatar.parent.mkdir()
    avatar.write_bytes(sample((256, 256)))
    folder = save(project, full=True)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    assert manifest["verification"]["version"] == 2
    assert "private" not in json.dumps(manifest)
    result = drill.run(folder, TARGET, restore=True, trusted=True)
    assert not result["errors"] and result["revision"] == revision == "pg_0017"
    assert result["media"]["avatars"] == 1
    for table in ("auth_throttles", "comment_votes", "comments", "submissions", "notifications"):
        assert result["counts"][table] == 1
    assert drill.run(folder, TARGET, restore=False) == result
    target = create_engine(database_url().set(database=TARGET))
    try:
        with target.begin() as db:
            db.exec_driver_sql("UPDATE comment_votes SET choice='down'")
            db.exec_driver_sql("SELECT setval('notifications_id_seq', 1, false)")
        errors = drill.run(folder, TARGET, restore=False)["errors"]
        assert {"sequence.notifications", "fingerprints.comment_votes"} <= set(errors)
    finally:
        target.dispose()
    avatar.unlink()
    missing = save(project, full=True)
    with local_postgres.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql("CREATE DATABASE naiwa_restore_missing_avatar")
    report = drill.run(missing, "naiwa_restore_missing_avatar", restore=True, trusted=True)
    assert report["status"] == "blocked" and "missing_avatar" in report["errors"]
    edit_manifest(folder, lambda info: info.update(revision="pg_0018"))
    with pytest.raises(ValueError, match="Full Restore"):
        drill.run(folder, TARGET + "_future", restore=True, trusted=True)


def test_full_restore_blocks_missing_merge_original(project, local_postgres):
    media = project / "media"
    borrowed = sample((800, 180))
    digest = sha256(borrowed).hexdigest()
    for raw in (sample((91, 80)), borrowed):
        ingest(raw, Metadata(), media, local_postgres)
    options = Manual(ids=[1, 2], target_id=1, media_id=2)
    revision = merge(media, local_postgres, options)["revision"]
    merge(media, local_postgres, ManualCommit(**options.model_dump(exclude_unset=True), revision=revision,
                                              operation_id="borrow"))

    async def replace():
        app = create_app(media, engine=local_postgres, inbox=project / "inbox")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8765") as client:
            response = await client.put("/library/1/image", content=sample((510, 120)), headers={
                "X-Naiwa-Admin": "1", "Content-Type": "application/octet-stream", "X-Previous-Digest": digest})
            assert response.status_code == 200

    asyncio.run(replace())
    (project / "inbox/borrowed.png").write_bytes(borrowed)
    (media / "original/2.png").unlink()
    folder = save(project, full=True)
    result = drill.run(folder, TARGET, restore=True, trusted=True)
    assert result["status"] == "blocked", result
    assert "missing_original" in result["errors"]
    assert result["counts"]["accepted"] == 1
    assert not (drill.destination(folder, TARGET) / "completed.json").exists()


def test_cli_report_never_exposes_file_name(project, monkeypatch, capsys):
    folder = save(project)
    capsys.readouterr()
    (folder / "inbox/secret-photo.png").write_bytes(b"changed")
    monkeypatch.setattr("sys.argv", ["migration", "restore", str(folder), "--target", TARGET, "--json"])
    assert drill.main() == 1
    out = capsys.readouterr().out
    assert json.loads(out)["status"] == "blocked"
    assert "secret-photo" not in out and str(project) not in out
