"""Read-only probes for the deployed Admin container. Never use the developer .env."""
from datetime import datetime, timezone
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import re

from sqlalchemy import URL, create_engine
from sqlalchemy.engine import Engine

from app.models import ArchiveItem
from scripts.backup_bundle import check_root
from scripts.migration import unique_fields

GALLERY = Path("/data/gallery")
CA = "/srv/backend/deploy/prod-ca-2021.crt"


def production_engine(project: str, environment: str, db_ref: str, bucket: str, commit: str) -> Engine:
    env = os.environ
    expected = {
        "RAILWAY_PROJECT_ID": project, "RAILWAY_ENVIRONMENT_ID": environment, "RAILWAY_SERVICE_NAME": "admin",
        "RAILWAY_ENVIRONMENT_NAME": "production", "RAILWAY_GIT_COMMIT_SHA": commit,
        "DB_REF": db_ref, "R2_BUCKET": bucket, "NAIWA_PRODUCTION": "1", "NAIWA_STORAGE": str(GALLERY),
        "NAIWA_DB_NAME": "postgres", "NAIWA_DB_PORT": "5432", "NAIWA_DB_SSLMODE": "verify-full",
        "NAIWA_DB_SSLROOTCERT": CA,
    }
    host = env.get("NAIWA_DB_HOST", "")
    if (any(not value or env.get(k) != value for k, value in expected.items())
            or not re.fullmatch("[0-9a-f]{40}", commit)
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
    active = False
    checked = None
    verified = None
    completed = False
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            event = json.loads(line, object_pairs_hook=unique_fields)
            if not isinstance(event, dict):
                raise ValueError("无效的备份事件")
            kind = event.get("event")
            remote = event.get("location") == "remote"
            if kind in ("staged", "snapshot_failed", "backup_start"):
                active = kind == "backup_start" and remote
                checked = verified = None
                completed = False
            elif active and remote and kind == "checked":
                checked = event.get("snapshot")
            elif active and remote and kind == "restore_verified":
                if (checked and event.get("original") == checked and re.fullmatch("[0-9a-f]{64}", checked)
                        and re.fullmatch("[0-9a-f]{64}", event.get("snapshot", ""))):
                    verified = event
            elif active and kind == "backup_complete":
                completed = True
                active = False
    if not completed or not verified:
        raise ValueError("缺少已完成的远端备份")
    stamp = datetime.fromisoformat(verified["time"])
    if not stamp.tzinfo or not 0 <= (now - stamp).total_seconds() <= 86400:
        raise ValueError("备份超过 24 小时或时间无效")
    return {"snapshot": verified["snapshot"], "verifiedAt": stamp.isoformat()}


def restore_evidence(path: Path, snapshot: str, verified_at: str) -> bool:
    """An operator's record of a separate full restore, never inferred from Restic tags."""
    check_root(path, directory=False)
    if path.stat().st_size > 16384:
        return False
    proof = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(proof, dict) or proof.get("format") != "naiwa.restore-drill.v1":
        return False
    if not (proof.get("snapshot") == snapshot and proof.get("project") == os.environ["RAILWAY_PROJECT_ID"]
            and proof.get("environment") == os.environ["RAILWAY_ENVIRONMENT_ID"]
            and proof.get("dbRef") == os.environ["DB_REF"]
            and all(proof.get(k) is True for k in ("database", "media", "inbox", "avatars"))):
        return False
    completed = datetime.fromisoformat(proof["completedAt"])
    return bool(completed.tzinfo and datetime.fromisoformat(verified_at) <= completed <= datetime.now(timezone.utc))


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
