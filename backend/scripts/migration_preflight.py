"""Inspect migration readiness. No uploads, locks for writing, DDL or ID allocation."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Iterator
from zipfile import BadZipFile, ZipFile

from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import ArchiveItem, Series, Tag
from scripts import migration, preflight_cloud as cloud
from scripts.backup import project_path
from scripts.backup_bundle import Source, check_root
from scripts.migration_import import checksum_checked, plan_media, sandbox
from scripts.migration_package import manifest_for
from scripts.migration_validation import REVISION, validate


class Report:
    def __init__(self, production: bool):
        self.production = production
        self.checks: list[dict] = []

    def add(self, check: str, passed: bool, *, warning: bool = False, **details):
        status = "PASS" if passed else "WARNING" if warning else "BLOCKED"
        self.checks.append(dict(check=check, status=status, **details))

    def result(self) -> dict:
        states = {item["status"] for item in self.checks}
        status = next((s for s in ("BLOCKED", "WARNING") if s in states), "PASS")
        return dict(format="naiwa.preflight.v1", mode="production" if self.production else "sandbox",
                    checkedAt=datetime.now(timezone.utc).isoformat(), readOnly=True,
                    status=status, checks=self.checks)


def management_access(conn: Connection, report: Report) -> bool:
    # A table grant alone can make EXISTS silently return false under RLS.
    rows = conn.exec_driver_sql("""
        WITH restrictions AS (
            SELECT tablename, cmd FROM pg_policies p
            WHERE schemaname='public' AND permissive='RESTRICTIVE'
              AND ('public'=ANY(p.roles) OR EXISTS (
                  SELECT FROM pg_roles r WHERE r.rolname=ANY(p.roles) AND pg_has_role(r.oid,'USAGE')
              ))
        )
        SELECT name,
               has_table_privilege('public.' || name, 'SELECT') AND
               row_security_active('public.' || name) AND m.qual='true' AND
               NOT EXISTS (SELECT FROM restrictions WHERE tablename=name AND cmd IN ('ALL','SELECT')) AS readable,
               m.with_check='true' AND NOT EXISTS (
                   SELECT FROM restrictions WHERE tablename=name
                     AND (cmd IN ('ALL','INSERT') OR (name='memes' AND cmd='UPDATE'))
               ) AS writable
        FROM unnest(ARRAY['user_likes','notifications','comments','submissions','restore_sources',
            'meme_merges','memes','tags','series','meme_tags']) AS required(name)
        LEFT JOIN pg_policies m ON m.schemaname='public' AND m.tablename=name
          AND m.policyname='naiwa_management' AND m.cmd='ALL' AND m.permissive='PERMISSIVE'
          AND m.roles=ARRAY['naiwa_admin']::name[]
        ORDER BY name
    """).all()
    missing = [row.name for row in rows if not row.readable]
    report.add("rollback_reads", not missing, missing=missing)
    return all(row.readable and row.writable for row in rows if row.name in {"memes", "tags", "series", "meme_tags"})


def service_access(conn: Connection, report: Report) -> None:
    # Check the columns used by Archive.media and the two schemas dumped by cloud_backup.
    publisher, backup = conn.exec_driver_sql("""
        WITH restrictions AS (
            SELECT actor.rolname, p.schemaname, p.tablename, p.cmd
            FROM pg_roles actor CROSS JOIN pg_policies p
            WHERE actor.rolname IN ('naiwa_publisher','naiwa_backup')
              AND p.schemaname IN ('public','naiwa_ops') AND p.permissive='RESTRICTIVE'
              AND ('public'=ANY(p.roles) OR EXISTS (
                  SELECT FROM pg_roles r WHERE r.rolname=ANY(p.roles) AND pg_has_role(actor.oid,r.oid,'USAGE')
              ))
        )
        SELECT (SELECT rolcanlogin FROM pg_roles WHERE rolname='naiwa_publisher') AND
               has_database_privilege('naiwa_publisher',current_database(),'CONNECT') AND
               has_schema_privilege('naiwa_publisher','public','USAGE') AND
               has_schema_privilege('naiwa_publisher','naiwa_ops','USAGE') AND
               has_table_privilege('naiwa_publisher','naiwa_ops.publish','SELECT') AND
               has_column_privilege('naiwa_publisher','naiwa_ops.publish','staged','UPDATE') AND
               has_table_privilege('naiwa_publisher','naiwa_ops.publish','DELETE') AND
               NOT EXISTS (
                   SELECT FROM unnest(ARRAY['id','sha256','width','height','extension','media_owner_id',
                       'media_version','deleted_at','merged_into_id']) AS media(col)
                   WHERE NOT has_column_privilege('naiwa_publisher','public.memes',col,'SELECT')
               ) AND EXISTS (
                   SELECT FROM pg_policies WHERE schemaname='public' AND tablename='memes'
                     AND policyname='naiwa_visible_media' AND permissive='PERMISSIVE' AND cmd='SELECT'
                     AND roles=ARRAY['naiwa_publisher']::name[]
                     AND qual='((deleted_at IS NULL) AND (merged_into_id IS NULL))'
               ) AND NOT EXISTS (
                   SELECT FROM restrictions WHERE rolname='naiwa_publisher'
                     AND schemaname='public' AND tablename='memes' AND cmd IN ('ALL','SELECT')
               ),
               (SELECT rolcanlogin FROM pg_roles WHERE rolname='naiwa_backup') AND
               has_database_privilege('naiwa_backup',current_database(),'CONNECT') AND
               has_schema_privilege('naiwa_backup','public','USAGE') AND
               has_schema_privilege('naiwa_backup','naiwa_ops','USAGE') AND
               (SELECT count(*) FROM pg_tables WHERE schemaname IN ('public','naiwa_ops')) >= 23 AND
               NOT EXISTS (
                   SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname IN ('public','naiwa_ops') AND c.relkind IN ('r','p','S')
                     AND NOT CASE WHEN c.relkind='S' THEN has_sequence_privilege('naiwa_backup',c.oid,'SELECT')
                                  ELSE has_table_privilege('naiwa_backup',c.oid,'SELECT') END
               ) AND NOT EXISTS (
                   SELECT FROM pg_tables t WHERE t.schemaname IN ('public','naiwa_ops') AND t.rowsecurity
                     AND NOT EXISTS (
                         SELECT FROM pg_policies p WHERE p.schemaname=t.schemaname AND p.tablename=t.tablename
                           AND p.policyname='naiwa_backup_read' AND p.permissive='PERMISSIVE'
                           AND p.cmd='SELECT' AND p.qual='true' AND 'naiwa_backup'=ANY(p.roles)
                     )
               ) AND NOT EXISTS (
                   SELECT FROM restrictions WHERE rolname='naiwa_backup' AND cmd IN ('ALL','SELECT')
               )
    """).one()
    report.add("permission_publisher", bool(publisher))
    report.add("permission_backup", bool(backup))


def production_checks(conn: Connection, report: Report) -> None:
    # Ask for privileges, never grant them or attempt a trial write.
    writable = management_access(conn, report)
    service_access(conn, report)
    privileges = conn.exec_driver_sql("""
        SELECT has_table_privilege('public.memes','INSERT') AND
               has_table_privilege('public.memes','UPDATE') AND
               has_table_privilege('public.meme_tags','INSERT') AND
               has_table_privilege('public.tags','INSERT') AND has_table_privilege('public.series','INSERT') AND
               has_sequence_privilege('public.memes_id_seq','USAGE') AND
               has_sequence_privilege('public.tags_id_seq','USAGE') AND
               has_sequence_privilege('public.series_id_seq','USAGE') AS ingest,
               has_column_privilege('public.visitor_likes','meme_id','SELECT') AND
               NOT has_column_privilege('public.visitor_likes','meme_id','SELECT WITH GRANT OPTION') AND
               row_security_active('public.visitor_likes') AND
               NOT has_any_column_privilege('public.visitors','SELECT,INSERT,UPDATE,REFERENCES') AND
               NOT has_table_privilege('public.visitors','DELETE,TRUNCATE,TRIGGER') AND
               NOT has_any_column_privilege('public.visitor_likes','INSERT,UPDATE,REFERENCES') AND
               NOT has_table_privilege('public.visitor_likes','DELETE,TRUNCATE,TRIGGER') AND
               NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid='public.visitor_likes'::regclass
                           AND attnum>0 AND NOT attisdropped AND attname<>'meme_id'
                           AND has_column_privilege(attrelid,attnum,'SELECT')) AND
               EXISTS (SELECT FROM pg_policies WHERE schemaname='public' AND tablename='visitor_likes'
                       AND policyname='naiwa_migration_likes' AND cmd='SELECT' AND permissive='PERMISSIVE' AND qual='true'
                       AND roles=ARRAY['naiwa_admin']::name[]) AND
               NOT EXISTS (SELECT FROM pg_policies WHERE schemaname='public' AND tablename='visitor_likes'
                           AND cmd IN ('ALL','SELECT') AND permissive='RESTRICTIVE') AS legacy_likes,
               has_column_privilege('naiwa_ops.publish','queued_at','SELECT') AND
               NOT row_security_active('naiwa_ops.publish') AS queue
    """).mappings().one()
    report.add("permission_ingest", writable and privileges["ingest"])
    report.add("permission_legacy_likes", privileges["legacy_likes"])
    report.add("permission_queue", privileges["queue"])
    if privileges["legacy_likes"]:
        conn.exec_driver_sql("SELECT meme_id FROM public.visitor_likes LIMIT 1").close()
    # 02_operations.sql creates each SECURITY DEFINER function as the owner of its target table.
    # pg_trigger.tgtype: 21 = AFTER ROW INSERT/UPDATE, 60 = AFTER STATEMENT INSERT/UPDATE/DELETE/TRUNCATE.
    enabled = conn.exec_driver_sql("""
        SELECT count(*) FROM pg_trigger t JOIN pg_proc f ON f.oid=t.tgfoid
        WHERE t.tgrelid='public.memes'::regclass AND t.tgenabled IN ('O','A')
          AND t.tgqual IS NULL AND f.prosecdef AND f.pronamespace='naiwa_ops'::regnamespace
          AND ((t.tgname='invalidate_edge' AND f.proname='invalidate' AND t.tgtype=60 AND cardinality(t.tgattr)=0
                AND f.proowner=(SELECT relowner FROM pg_class WHERE oid='naiwa_ops.revision'::regclass))
            OR (t.tgname='enqueue_media' AND f.proname='enqueue' AND t.tgtype=21 AND cardinality(t.tgattr)=5
                AND f.proowner=(SELECT relowner FROM pg_class WHERE oid='naiwa_ops.publish'::regclass)
                AND (SELECT array_agg(attname) FROM pg_attribute
                     WHERE attrelid=t.tgrelid AND attnum=ANY(t.tgattr) AND NOT attisdropped)
                    @> ARRAY['sha256','deleted_at','merged_into_id','media_version','media_owner_id']::name[]))
    """).scalar_one()
    report.add("publish_triggers", enabled == 2)
    if privileges["queue"]:
        pending, stale = conn.exec_driver_sql("""
            SELECT count(queued_at), count(queued_at) FILTER (WHERE queued_at < now() - interval '15 minutes')
            FROM naiwa_ops.publish
        """).one()
        report.add("publish_queue", not pending, warning=not stale, pending=pending, overdue=stale)


def inspect_database(engine: Engine, report: Report):
    with Session(engine) as db:
        conn = db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
        conn.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
        if conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() != "on":
            raise ValueError("需要只读事务")
        if report.production:
            conn.exec_driver_sql("SET LOCAL search_path = pg_catalog, public, pg_temp")
            safe = conn.exec_driver_sql("""
                SELECT current_database()='postgres' AND current_user='naiwa_admin' AND
                       NOT (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication)
                FROM pg_roles WHERE rolname=current_user
            """).scalar_one()
            if not safe:
                raise ValueError("错误的运行角色")
            report.add("admin_identity", True)
            production_checks(conn, report)
        version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
        report.add("revision", version == REVISION, expected=REVISION)
        if version != REVISION:
            raise ValueError("版本不一致")
        schema = "public" if report.production else conn.exec_driver_sql("SELECT current_schema()").scalar_one()
        # A revision marker alone does not guarantee the critical migration objects survived.
        identity, ranking, unique_digest = conn.exec_driver_sql("""
            SELECT EXISTS (
                SELECT FROM pg_attribute WHERE attrelid='memes'::regclass AND attname='id'
                AND attidentity IN ('a','d') AND NOT attisdropped
            ), EXISTS (
                SELECT FROM pg_index WHERE indrelid='memes'::regclass
                AND indexrelid=to_regclass('ix_memes_visible_rank') AND indisvalid AND indisready
            ), EXISTS (
                SELECT FROM pg_index i JOIN pg_attribute a
                  ON a.attrelid=i.indrelid AND a.attnum=i.indkey[0]
                WHERE i.indrelid='memes'::regclass AND i.indisunique AND i.indisvalid AND i.indisready
                  AND i.indpred IS NULL AND i.indnkeyatts=1 AND a.attname='sha256'
            )
        """).one()
        report.add("schema_objects", identity and ranking and unique_digest,
                   identityColumn=identity, visibleRank=ranking, uniqueDigest=unique_digest)
        # Read the catalogue only. nextval would consume an ID, including in a dry run.
        sequence = conn.exec_driver_sql("""
            SELECT last_value, increment_by, cycle, max_value, cache_size FROM pg_sequences
            WHERE schemaname=%s AND sequencename='memes_id_seq'
              AND pg_get_serial_sequence('memes', 'id')::regclass='memes_id_seq'::regclass
        """, (schema,)).one()
        rows, known = migration.snapshot_rows(db)
        tags = set(db.scalars(select(Tag.name)))
        series = set(db.scalars(select(Series.name)))
        highest = max((row.id for row in rows), default=0)
        value = sequence.last_value
        ready = (value is not None and value >= highest and value < sequence.max_value) or (
            value is None and not rows and not report.production)
        report.add("identity", ready and sequence.increment_by == 1 and not sequence.cycle and sequence.cache_size == 1,
                   maxId=highest, sequenceLast=value)
        return rows, known, tags, series


def inspect_files(media: Path, queue: Path, rows: list[ArchiveItem], known: dict[int, set[str]],
                  required: int, report: Report) -> None:
    for path in (media, media / "original", media / "320", media / "640", queue):
        if report.production or os.path.lexists(path):
            check_root(path)
    volume = media if report.production else media.parent
    free = shutil.disk_usage(volume).free
    report.add("storage", free >= required and os.access(volume, os.W_OK), freeBytes=free, estimatedBytes=required)
    broken = incomplete = 0
    for row, original, _, missing in migration.originals(media, rows, known):
        incomplete += int(missing)
        try:
            if checksum_checked(original) != row.sha256 or original.stat().st_size != row.file_size:
                broken += 1
        except (ValueError, OSError):
            broken += 1
    report.add("originals", not broken and (bool(rows) or not report.production),
               total=len(rows), damaged=broken)
    report.add("history", not incomplete, incomplete=incomplete)


def inspect_cloud(media: Path, rows: list[ArchiveItem], proof: Path | None, report: Report) -> None:
    try:
        backup = cloud.backup_status(media / "backup/events.jsonl", datetime.now(timezone.utc))
    except (OSError, KeyError, ValueError, TypeError):
        report.add("remote_backup", False)
        report.add("full_restore_record", False)
    else:
        report.add("remote_backup", True, verifiedAt=backup["verifiedAt"], snapshotPrefix=backup["snapshot"][:12])
        try:
            restored = bool(proof and cloud.restore_evidence(proof, backup["snapshot"], backup["verifiedAt"]))
        except (OSError, KeyError, ValueError, TypeError):
            restored = False
        report.add("full_restore_record", restored)
    visible = (r for r in rows if not r.deleted_at and not r.merged_into_id and not r.review_pending)
    sample = max(visible, key=lambda row: max(row.width, row.height), default=None)
    try:
        count = cloud.sample_r2(sample) if sample else 0
    except Exception:
        # Do not expose provider errors or credentials in shareable reports.
        count = 0
    report.add("r2_sample", count > 0, keysRead=count)


def inspect_target(engine: Engine, root: Path, report: Report, package: Path | None, proof: Path | None = None) -> None:
    media = root if report.production else root / "media"
    queue = root / "inbox"
    catalog = None
    required = 0
    if package:
        check_root(package, directory=False)
        before = Source.read(package)
        digest = checksum_checked(package)
        with ZipFile(package) as archive:
            catalog = validate(archive)
        if before != Source.read(package):
            raise ValueError("ZIP 在检查期间改变")
        # Allow for the original, a rollback copy and up to two uncompressed RGBA previews.
        required = 2 * before.size + sum(4 * limit**2 for p in catalog.items if p.id
                                         for limit in (320, 640) if max(p.width, p.height) > limit)
        manifest = manifest_for(catalog, REVISION)
        report.add("package", True, packageSha256=digest, published=manifest["published"],
                   waiting=manifest["waiting"], draftsMatched=manifest["draftsMatched"])
    else:
        report.add("package", False, warning=True, reason="inventory_only")
    rows, known, tags, series = inspect_database(engine, report)
    inspect_files(media, queue, rows, known, required, report)
    if catalog:
        decisions, new_tags, new_series = plan_media(catalog, media, queue, rows, known, tags, series)
        counts = dict(Counter(d.status for d in decisions))
        review = set(counts) - {"publish", "queue", "duplicate", "waiting"}
        report.add("projection", not review, warning=True, counts=counts, newTags=len(new_tags), newSeries=len(new_series))
    if report.production:
        inspect_cloud(media, rows, proof, report)


@contextmanager
def target_engine(args: argparse.Namespace) -> Iterator[tuple[Engine, Path]]:
    if args.sandbox:
        with sandbox(args.sandbox) as engine:
            yield engine, args.sandbox
    else:
        engine = cloud.production_engine(args.project, args.environment, args.db_ref, args.bucket, args.commit)
        try:
            yield engine, cloud.GALLERY
        finally:
            engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="C4.1 只读检查，不上传、不入库、不分配 ID")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--sandbox", type=project_path)
    target.add_argument("--production", action="store_true", help="仅限 Railway Admin 容器内显式选择")
    parser.add_argument("package", nargs="?", type=project_path)
    for flag in ("project", "environment", "db-ref", "bucket", "commit"):
        parser.add_argument("--" + flag)
    parser.add_argument("--restore-report", type=project_path)
    args = parser.parse_args(argv)
    identity = [args.project, args.environment, args.db_ref, args.bucket, args.commit]
    if (args.production and not all(identity)) or (args.sandbox and (any(identity) or args.restore_report)):
        parser.error("Production 必须显式核对 project、environment、db-ref、bucket、commit。sandbox 不接受云端参数")
    report = Report(args.production)
    try:
        with target_engine(args) as (engine, root):
            report.add("target", True)
            inspect_target(engine, root, report, args.package, args.restore_report)
    except (SQLAlchemyError, OSError, ValueError, KeyError, TypeError, RecursionError, NotImplementedError,
            BadZipFile) as exc:
        report.add("incomplete", False, reason=type(exc).__name__)
    result = report.result()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"PASS": 0, "WARNING": 1, "BLOCKED": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
