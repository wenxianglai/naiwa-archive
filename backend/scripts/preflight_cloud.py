"""Read-only probes for the deployed Admin container. Never use the developer .env."""
from collections import deque
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import re

from sqlalchemy import URL, create_engine
from sqlalchemy.engine import Engine

from app.models import ArchiveItem
from scripts.backup_bundle import Source, check_root
from scripts.migration import read_file, unique_fields

GALLERY = Path("/data/gallery")
CA = "/srv/backend/deploy/prod-ca-2021.crt"
RELEASE_COMMIT = Path("/srv/backend/deploy/release-commit.txt")


def deployed_commit() -> str:
    """Accept platform Git metadata or the release-built, immutable image marker."""
    platform = os.environ.get("RAILWAY_GIT_COMMIT_SHA")
    if not os.path.lexists(RELEASE_COMMIT):
        return platform or ""
    check_root(RELEASE_COMMIT, directory=False)
    info = RELEASE_COMMIT.stat()
    if info.st_uid != 0 or info.st_mode & 0o222 or info.st_size != 41:
        raise ValueError("部署版本文件属性不符")
    raw = RELEASE_COMMIT.read_bytes()
    if not re.fullmatch(rb"[0-9a-f]{40}\n", raw):
        raise ValueError("部署版本文件格式不符")
    revision = raw[:-1].decode("ascii")
    if platform is not None and platform != revision:
        raise ValueError("平台与构建版本不一致")
    return revision


def production_engine(project: str, environment: str, db_ref: str, bucket: str, commit: str) -> Engine:
    env = os.environ
    expected = {
        "RAILWAY_PROJECT_ID": project, "RAILWAY_ENVIRONMENT_ID": environment, "RAILWAY_SERVICE_NAME": "admin",
        "RAILWAY_ENVIRONMENT_NAME": "production",
        "DB_REF": db_ref, "R2_BUCKET": bucket, "NAIWA_PRODUCTION": "1", "NAIWA_STORAGE": GALLERY.as_posix(),
        "NAIWA_DB_NAME": "postgres", "NAIWA_DB_PORT": "5432", "NAIWA_DB_SSLMODE": "verify-full",
        "NAIWA_DB_SSLROOTCERT": CA,
    }
    host = env.get("NAIWA_DB_HOST", "")
    if (any(not value or env.get(k) != value for k, value in expected.items())
            or not re.fullmatch("[0-9a-f]{40}", commit) or deployed_commit() != commit
            or not re.fullmatch("[a-z0-9]+", db_ref)
            or not re.fullmatch(r"[a-z0-9.-]+\.pooler\.supabase\.com", host)
            or any(env.get(k) for k in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"))
            or not env.get("NAIWA_ADMIN_PASSWORD")):
        raise ValueError("目标环境、版本或连接参数不匹配")
    check_root(GALLERY)
    check_root(Path(CA), directory=False)
    url = URL.create("postgresql+psycopg", username=f"naiwa_admin.{db_ref}", password=env["NAIWA_ADMIN_PASSWORD"],
                     host=host, port=5432, database="postgres", query={"sslmode": "verify-full", "sslrootcert": CA})
    return create_engine(url, connect_args={"connect_timeout": 5, "prepare_threshold": None},
                         isolation_level="REPEATABLE READ", execution_options={"postgresql_readonly": True})


def backup_status(path: Path, now: datetime) -> dict:
    """An incomplete or failed newer attempt supersedes any previous success."""
    check_root(path, directory=False)
    before = Source.read(path)
    # A newer collection may stop at collection_start, dump or command_error.
    # Only its uninterrupted success sequence at the very end proves the latest run.
    expected = ["backup_start", "snapshot", "checked", "restore_verified", "backup_complete"]
    events: deque[dict] = deque(maxlen=len(expected))
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            event = json.loads(line, object_pairs_hook=unique_fields)
            if not isinstance(event, dict):
                raise ValueError("无效的备份事件")
            events.append(event)
    if before != Source.read(path) or [e.get("event") for e in events] != expected:
        raise ValueError("缺少已完成的远端备份")
    start, saved, checked, verified, complete = events
    if (any(e.get("location") != "remote" for e in (start, saved, checked, verified))
            or complete.get("location", "remote") != "remote"):
        raise ValueError("备份位置不匹配")
    original, published = saved.get("snapshot", ""), verified.get("snapshot", "")
    if (not re.fullmatch("[0-9a-f]{64}", original) or not re.fullmatch("[0-9a-f]{64}", published)
            or original == published or checked.get("snapshot") != original or verified.get("original") != original):
        raise ValueError("备份快照不匹配")
    times = [datetime.fromisoformat(e.get("time", "")) for e in events]
    verified_at, completed_at = times[-2:]
    if (any(t.tzinfo is None for t in times) or times != sorted(times) or completed_at > now
            or now - verified_at > timedelta(hours=24)):
        raise ValueError("备份超过 24 小时或时间无效")
    return {"snapshot": published, "verifiedAt": verified_at.isoformat()}


def restore_evidence(path: Path, snapshot: str, verified_at: str) -> bool:
    """An operator's record of a separate full restore, never inferred from Restic tags."""
    check_root(path, directory=False)
    if path.stat().st_size > 16384:
        return False
    proof = json.loads(read_file(path).decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(proof, dict) or proof.get("format") != "naiwa.restore-drill.v1":
        return False
    if not (proof.get("snapshot") == snapshot and proof.get("project") == os.environ["RAILWAY_PROJECT_ID"]
            and proof.get("environment") == os.environ["RAILWAY_ENVIRONMENT_ID"]
            and proof.get("dbRef") == os.environ["DB_REF"]
            and all(proof.get(k) is True for k in ("database", "media", "inbox", "avatars"))):
        return False
    completed = datetime.fromisoformat(proof["completedAt"])
    return bool(completed.tzinfo and datetime.fromisoformat(verified_at) < completed <= datetime.now(timezone.utc))


def sample_r2(row: ArchiveItem) -> int:
    """One existing original and its distinct preview keys. No bucket listing or writes."""
    env = os.environ
    account = env["R2_ACCOUNT_ID"]
    if not re.fullmatch("[0-9a-f]{32}", account) or not env["R2_ACCESS_KEY_ID"] or not env["R2_SECRET_ACCESS_KEY"]:
        raise ValueError("缺少 R2 配置")
    config = import_module("botocore.config").Config(connect_timeout=4, read_timeout=10, retries={"max_attempts": 1})
    client = import_module("boto3").client(
        "s3", region_name="auto", endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
        aws_access_key_id=env["R2_ACCESS_KEY_ID"], aws_secret_access_key=env["R2_SECRET_ACCESS_KEY"], config=config,
    )
    try:
        bucket = env["R2_BUCKET"]
        original = row.r2_key("original")
        with client.get_object(Bucket=bucket, Key=original)["Body"] as body:
            digest = sha256()
            while chunk := body.read(1024 * 1024):
                digest.update(chunk)
            if digest.hexdigest() != row.sha256:
                raise ValueError("R2 原图不一致")
        previews = {row.r2_key("320"), row.r2_key("640")} - {original}
        for key in previews:
            if client.head_object(Bucket=bucket, Key=key)["ContentLength"] <= 0:
                raise ValueError("R2 预览为空")
        return 1 + len(previews)
    finally:
        client.close()
