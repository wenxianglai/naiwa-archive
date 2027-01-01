"""从云端生产图库备份到现有的加密远程仓库。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import sql

WORK = Path(os.environ["NAIWA_BACKUP_HOME"])
MEDIA = Path(os.environ["NAIWA_STORAGE"]) / "original"
RESTIC = os.environ.get("NAIWA_RESTIC", "restic")
PG = Path(os.environ["NAIWA_PG_BIN"])
LOG = WORK / "events.jsonl"
LOCAL = str(WORK / "local-repository")
REMOTE = os.environ.get("NAIWA_BACKUP_REMOTE", "")
TAG = "naiwa-production"
PENDING = "naiwa-pending"


def record(event, **values):
    line = json.dumps(dict(time=datetime.now(UTC).isoformat(), event=event, **values))
    print(line, flush=True)
    with LOG.open("a", encoding="utf8") as f:
        f.write(line + "\n")


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def sha(path):
    require(
        stat.S_ISREG(path.lstat().st_mode) and not getattr(path.lstat(), "st_reparse_tag", 0),
        "unsafe file",
    )
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(args, *, cwd=None, stdin=None, timeout=3600, forward=()):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PG", "AWS_", "RESTIC_", "NAIWA_", "AVATAR_")) or k.startswith(forward)
    }
    p = subprocess.run(
        args,
        stdin=stdin,
        cwd=cwd,
        capture_output=True,
        env=env,
        timeout=timeout,
        check=False,
    )
    if p.returncode:
        msg = p.stderr.decode("utf8", errors="replace")
        errors = [
            "AccessDenied",
            "permission denied",
            "password authentication failed",
            "SSH authentication failed",
            "does not exist",
            "already exists",
            "timeout",
            "not found",
            "InvalidArgument",
            "network",
            "certificate",
            "repository is already locked",
        ]
        record(
            "command_error",
            program=Path(args[0]).name,
            code=p.returncode,
            hints=[s for s in errors if s.lower() in msg.lower()],
        )
        raise RuntimeError("command failed")
    return p.stdout.decode("utf8", errors="replace")


def restic(repo, *args, cwd=None):
    require(repo in (LOCAL, REMOTE) and repo, "repository missing")
    return run(
        [RESTIC, "--repo", repo, "--retry-lock", "30m", *args],
        cwd=cwd,
        timeout=6 * 3600,
        forward=("RESTIC_PASSWORD", "AWS_") if repo == REMOTE else ("RESTIC_PASSWORD",),
    )


def database(stage):
    require(
        os.environ["PGUSER"].split(".")[0] == "naiwa_backup" and os.environ["PGSSLMODE"] == "verify-full",
        "unexpected backup role or TLS mode",
    )
    with psycopg.connect("", connect_timeout=15, prepare_threshold=None) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot = conn.execute("SELECT pg_export_snapshot()").fetchone()[0]
        tables = conn.execute("""SELECT schemaname,tablename FROM pg_tables
            WHERE schemaname IN ('public','naiwa_ops') ORDER BY 1,2""").fetchall()
        require(len(tables) >= 23, "missing tables")
        missing = conn.execute("""SELECT count(*) FROM pg_tables t WHERE schemaname IN ('public','naiwa_ops')
             AND rowsecurity AND NOT EXISTS (SELECT FROM pg_policies p WHERE p.schemaname=t.schemaname
             AND p.tablename=t.tablename AND p.policyname='naiwa_backup_read' AND p.qual='true'
             AND 'naiwa_backup'=ANY(p.roles) AND p.cmd='SELECT')""").fetchone()[0]
        require(not missing, "read policy missing")
        counts = {}
        for schema, name in tables:
            counts[schema + "." + name] = conn.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, name))
            ).fetchone()[0]
        items = conn.execute(
            # An active merge can retain the only reference to the file needed by Undo.
            """
            SELECT coalesce(media_owner_id,id), media_version, extension, sha256 FROM memes
            UNION
            SELECT (media->>'owner')::bigint, media->>'media_version', media->>'extension', media->>'sha256'
              FROM (SELECT snapshot->'after'->'media' AS media FROM meme_merges WHERE undone_at IS NULL) AS active
            """
        ).fetchall()
        history = conn.execute("""
            SELECT id, NULL::text FROM memes
             WHERE id NOT IN (SELECT coalesce(media_owner_id, id) FROM memes)
            UNION SELECT meme_id, sha256 FROM restore_sources
        """).fetchall()
        avatars = [
            "user_avatars/" + str(uid) + "-" + version + ".png"
            for uid, version in conn.execute(
                "SELECT id,custom_avatar FROM users WHERE custom_avatar IS NOT NULL"
            )
        ]
        avatars += ["avatars/" + name for (name,) in conn.execute("SELECT filename FROM avatars")]
        run(
            [
                str(PG / "pg_dump"),
                "-w",
                "-Fc",
                "--no-owner",
                "--no-privileges",
                "--enable-row-security",
                "--schema=public",
                "--schema=naiwa_ops",
                "--snapshot=" + snapshot,
                "--file",
                str(stage / "archive.dump"),
            ],
            forward=("PG",),
            timeout=900,
        )
    run(
        [str(PG / "pg_restore"), "-f", os.devnull, str(stage / "archive.dump")],
        timeout=900,
    )
    record(
        "dump",
        tables=len(counts),
        images=len(items),
        avatars=len(avatars),
        users=counts["public.users"],
    )
    return counts, items, avatars, history


def collect(stage):
    from app.services.media import media_name
    from scripts.inbox_files import review_lock

    counts, items, avatars, history = database(stage)
    expected = {}
    replaced = {owner for owner, _ in history}
    for ident, version, ext, digest in items:
        key = media_name(ident, version, ext)
        if version:
            replaced.add(ident)
        require(
            re.fullmatch(r"[0-9]+(?:-[a-f0-9]{32})?\.(jpg|png|gif)", key),
            "invalid filename",
        )
        require(expected.setdefault(key, digest) == digest, "ambiguous media")
    original = stage / "original"
    original.mkdir()
    require(MEDIA.resolve() == MEDIA and not getattr(MEDIA.lstat(), "st_reparse_tag", 0), "unsafe media folder")
    # Retain prior, app-named originals used by exact duplicate checks after replacement.
    for source in MEDIA.iterdir():
        match = re.fullmatch(r"([0-9]+)(?:-[a-f0-9]{32})?\.(jpg|png|gif)", source.name)
        if match and int(match[1]) in replaced and source.name not in expected:
            expected[source.name] = sha(source)
    copies = {(int(re.split(r"[-.]", name, 1)[0]), digest) for name, digest in expected.items()}
    require(all((owner, digest) in copies for owner, digest in history if digest), "missing restore source")
    for filename, digest in expected.items():
        target = original / filename
        source = MEDIA / filename
        require(sha(source) == digest, "source hash mismatch")
        os.link(source, target)
    from avatar_transfer import fetch

    fetch("ready")
    missing = []
    for name in avatars:
        require(re.fullmatch(r"(user_avatars|avatars)/[a-zA-Z0-9_.-]+\.png", name), "invalid avatar path")
        dest = stage / name
        dest.parent.mkdir(exist_ok=True)
        try:
            data = fetch(name)
            require(data.startswith(b"\x89PNG\r\n\x1a\n"), "bad avatar")
            dest.write_bytes(data)
        except Exception:
            missing.append(name)
    inbox = MEDIA.parent / "inbox"
    require(inbox.is_dir() and inbox.resolve() == inbox, "unsafe inbox")
    # Only freeze local file moves while taking hard links. The dump, network
    # calls, hashing and backup run outside the review lock.
    with review_lock(inbox):
        seed = MEDIA.parent / ".inbox-seeded"
        if seed.exists():
            require(seed.resolve() == seed and seed.is_file(), "unsafe seed marker")
            os.link(seed, stage / seed.name)
        for src in inbox.rglob("*"):
            if (
                src.is_file()
                and src.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
                and src.resolve() == src
            ):
                dest = stage / "inbox" / src.relative_to(inbox)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.link(src, dest)
    files = {p.relative_to(stage).as_posix(): sha(p) for p in stage.rglob("*") if p.is_file()}
    require(
        all(files["original/" + k] == v for k, v in expected.items()),
        "staging mismatch",
    )
    manifest = {"counts": counts, "hashes": files, "missing_avatars": missing}
    (stage / "manifest.json").write_text(json.dumps(manifest, sort_keys=True), encoding="utf8")
    record("staged", files=len(files), missing_avatars=len(missing))
    return missing


def save_snapshot(repo, stage, tag):
    location = "local" if repo == LOCAL else "remote"
    record("backup_start", location=location)
    out = restic(
        repo,
        "backup",
        "--host",
        TAG,
        "--tag",
        tag,
        "--group-by",
        "host",
        "--json",
        ".",
        cwd=stage,
    )
    result = json.loads(out.strip().splitlines()[-1])
    ident = result["snapshot_id"]
    require(re.fullmatch("[a-f0-9]{64}", ident), "snapshot missing")
    record(
        "snapshot",
        location=location,
        snapshot=ident,
        files=result["total_files_processed"],
    )
    restic(repo, "check")
    record("checked", location=location, snapshot=ident)
    if tag != PENDING:
        return

    with tempfile.TemporaryDirectory(dir=WORK, prefix="verify-") as dest:
        restic(
            repo,
            "restore",
            ident,
            "--include",
            "**/archive.dump",
            "--include",
            "**/manifest.json",
            "--target",
            dest,
        )
        (manifest,) = Path(dest).rglob("manifest.json")
        require(sha(manifest) == sha(stage / "manifest.json"), "restored manifest differs")
        dump = manifest.parent / "archive.dump"
        require(
            sha(dump) == json.loads(manifest.read_text())["hashes"]["archive.dump"], "restored dump differs"
        )
        run([str(PG / "pg_restore"), "-f", os.devnull, str(dump)])

    out = restic(repo, "tag", "--set", f"{TAG},naiwa-verified", "--json", ident)
    # Restic 0.18.1 会先在标准输出打印加锁提示。
    changes = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    (published,) = [change["new_snapshot_id"] for change in changes if change.get("old_snapshot_id") == ident]
    require(re.fullmatch("[a-f0-9]{64}", published), "verified snapshot missing")
    record("restore_verified", location=location, snapshot=published, original=ident)


def backup(targets):
    # A connection or staging failure can precede the first dump or command_error.
    record("collection_start")
    failed = []
    with tempfile.TemporaryDirectory(dir=WORK, prefix="collect-") as folder:
        stage = Path(folder)
        missing = collect(stage)
        tag = "naiwa-partial" if missing else PENDING
        for repo in targets:
            try:
                save_snapshot(repo, stage, tag)
            except (
                RuntimeError,
                OSError,
                ValueError,
                KeyError,
                subprocess.SubprocessError,
            ) as exc:
                failed.append(type(exc).__name__)
                record(
                    "snapshot_failed",
                    location="local" if repo == LOCAL else "remote",
                    error=failed[-1],
                )
    require(not failed, "backup destination failed")
    require(not missing, "avatars missing, partial snapshots only")
    record("backup_complete")


if __name__ == "__main__":
    WORK.mkdir(exist_ok=True)
    backup([REMOTE])
