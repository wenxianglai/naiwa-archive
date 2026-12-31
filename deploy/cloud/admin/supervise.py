"""独立守护管理端、隧道、同步及备份进程。"""

import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

E = os.environ
BASE = {
    k: E[k]
    for k in (
        "PATH",
        "HOME",
        "PYTHONUNBUFFERED",
        "PYTHONDONTWRITEBYTECODE",
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "NAIWA_STORAGE",
        "NAIWA_PRODUCTION",
    )
}
ROOT = Path(E["NAIWA_STORAGE"])


def env(*keys):
    return dict(BASE, **{k: E[k] for k in keys})


def db(role):
    d = env("NAIWA_DB_HOST", "NAIWA_DB_PORT", "NAIWA_DB_SSLMODE", "NAIWA_DB_SSLROOTCERT", "NAIWA_DB_NAME")
    d.update(NAIWA_DB_USER=role + "." + E["DB_REF"], NAIWA_DB_PASSWORD=E[role.upper() + "_PASSWORD"])
    return d


def media():
    return env("R2_ACCOUNT_ID", "R2_BUCKET", "R2_SECRET_ACCESS_KEY", "R2_ACCESS_KEY_ID")


def backup():
    d = env("RESTIC_PASSWORD", "AVATAR_BACKUP_KEY", "AVATAR_API_SERVICE")
    d.update(
        PGUSER="naiwa_backup." + E["DB_REF"],
        PGPASSWORD=E["NAIWA_BACKUP_PASSWORD"],
        PGHOST=E["NAIWA_DB_HOST"],
        PGPORT="5432",
        PGDATABASE="postgres",
        PGSSLMODE="verify-full",
        PGSSLROOTCERT=E["NAIWA_DB_SSLROOTCERT"],
        NAIWA_PG_BIN="/usr/lib/postgresql/17/bin",
        NAIWA_BACKUP_HOME=str(ROOT / "backup"),
        AWS_DEFAULT_REGION="auto",
        AWS_ACCESS_KEY_ID=E["R2_ACCESS_KEY_ID"],
        AWS_SECRET_ACCESS_KEY=E["R2_SECRET_ACCESS_KEY"],
        NAIWA_BACKUP_REMOTE="s3:https://"
        + E["R2_ACCOUNT_ID"]
        + ".r2.cloudflarestorage.com/"
        + E["R2_BUCKET"]
        + "/backups/naiwa-production-v1",
        GOMAXPROCS="2",
        GOMEMLIMIT="260MiB",
    )
    return d


def stopped(*_):
    raise SystemExit(0)


def status(port, path):
    try:
        return httpx.get(f"http://127.0.0.1:{port}/" + path, timeout=3, trust_env=False).status_code
    except httpx.HTTPError:
        return 0


def main():
    seed = db("naiwa_admin") | media()
    for k in ("INBOX_SEED", "INBOX_NAME"):
        if k in E:
            seed[k] = E[k]
    subprocess.run([sys.executable, "-m", "bootstrap"], env=seed, check=True)
    admin = db("naiwa_admin") | env("NAIWA_ACCESS_TEAM", "NAIWA_ACCESS_AUD", "NAIWA_ACCESS_EMAIL")
    for k in ("NAIWA_CHECKS_ENV", "RAILWAY_GIT_COMMIT_SHA", "NAIWA_DEPLOYED_AT",
              "NAIWA_MODEL_OPERATOR_EMAIL", "NAIWA_MODEL_WORKER_KEY"):
        if k in E:
            admin[k] = E[k]
    processes = {}

    def start(key, args, settings):
        processes[key] = subprocess.Popen(args, env=settings)

    try:
        start(
            "portal",
            [
                sys.executable,
                "-m",
                "uvicorn",
                "admin.access:create_portal",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                "18766",
                "--no-proxy-headers",
                "--no-access-log",
                "--timeout-graceful-shutdown",
                "15",
            ],
            admin,
        )
        for _ in range(60):
            if processes["portal"].poll() is not None:
                raise RuntimeError("admin stopped")
            if status(18766, "") == 403:
                break
            time.sleep(1)
        else:
            raise RuntimeError("admin not ready")
        print("admin ready, unauthenticated access blocked")
        if E.get("TUNNEL_TOKEN"):
            start(
                "tunnel",
                [
                    "cloudflared",
                    "tunnel",
                    "--no-autoupdate",
                    "--metrics",
                    "127.0.0.1:20766",
                    "--loglevel",
                    "warn",
                    "run",
                ],
                env("TUNNEL_TOKEN"),
            )
        next_sync = next_backup = next_probe = 0
        marker = ROOT / ".last-backup"
        day = None
        failures = 0
        while True:
            for key, p in list(processes.items()):
                rc = p.poll()
                if rc is None:
                    continue
                if key in ("portal", "tunnel"):
                    raise RuntimeError(key + " stopped")
                del processes[key]
                print(key, "exit", rc)
                if key == "backup":
                    if rc == 0 and day is not None:
                        marker.write_text(day)
                    next_backup = time.time() + 1800
            if time.time() >= next_probe:
                healthy = status(18766, "") == 403 and (
                    "tunnel" not in processes or status(20766, "ready") == 200
                )
                failures = 0 if healthy else failures + 1
                if failures >= 6:
                    raise RuntimeError("unhealthy")
                print("admin and tunnel healthy" if healthy else "connecting")
                next_probe = time.time() + 60
            if "sync" not in processes and time.time() >= next_sync:
                start(
                    "sync",
                    [sys.executable, "-m", "scripts.publish_r2", "--stage", "--limit", "100"],
                    db("naiwa_publisher") | media(),
                )
                next_sync = time.time() + 120
            if "backup" not in processes and time.time() >= next_backup:
                day = (
                    (datetime.now(ZoneInfo("America/New_York")) - timedelta(hours=3, minutes=15))
                    .date()
                    .isoformat()
                )
                if not marker.exists() or marker.read_text().strip() != day:
                    start("backup", [sys.executable, "-m", "cloud_backup"], backup())
                next_backup = time.time() + 60
            time.sleep(3)
    finally:
        for p in processes.values():
            if p.poll() is None:
                p.terminate()
        for p in processes.values():
            try:
                p.wait(timeout=12)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stopped)
    main()
