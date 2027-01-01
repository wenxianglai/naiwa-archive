"""Read-only PostgreSQL schema snapshots and offline comparisons."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import os
import re
import sys
from tempfile import NamedTemporaryFile
from types import UnionType
from typing import Literal

from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.database import PROJECT, database
from scripts.schema_catalog import CATALOG, QUERIES


# Types after SQL definitions have been replaced by their digests. In particular,
# bool and int must stay distinct even though False == 0 and True == 1 in Python.
FIELDS: dict[str, dict[str, type | UnionType]] = {
    "schema": dict(owner=str),
    "enum": dict(owner=str, labels_sha256=str),
    "table": dict(kind=str, persistence=str, replica_identity=str, owner=str, rls=bool, force_rls=bool,
                  security_invoker=bool | None, security_barrier=bool | None, check_option=str | None,
                  parents=list, view_sha256=str | None, partition_key_sha256=str | None,
                  partition_bound_sha256=str | None),
    "column": dict(position=int, type=str, nullable=bool, not_null_pending=bool, not_null_no_inherit=bool,
                   identity=str, generated=str, collation=str, default_sha256=str | None),
    "constraint": dict(kind=str, validated=bool, deferrable=bool, deferred=bool, definition_sha256=str,
                       fk_triggers=list),
    "index": dict(unique_index=bool, valid=bool, primary_key=bool, replica_identity=bool, definition_sha256=str),
    "sequence": dict(type=str, start_value=int, increment=int, minimum=int, maximum=int, cache=int, cycle=bool,
                     persistence=str, owner=str, owned_table=str | None, owned_column=str | None),
    "trigger": dict(enabled=str, definition_sha256=str),
    "function": dict(kind=str, owner=str, security_definer=bool, definition_sha256=str),
    "policy": dict(command=str, permissive=bool, roles=list, using_sha256=str | None, check_sha256=str | None),
    "grant": dict(grantable=bool),
}

# Older v1 snapshots are still readable. Missing observations require review
# even when both snapshots came from the same earlier collector.
ADDED_FIELDS = {
    "table": {"security_invoker", "security_barrier", "check_option", "parents", "replica_identity"},
    "column": {"position", "not_null_pending", "not_null_no_inherit"},
    "constraint": {"fk_triggers"},
    "index": {"replica_identity"},
    "sequence": {"persistence"},
}


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    path: list[str]
    fields: dict[str, str | bool | int | list[str] | None]

    @property
    def key(self) -> tuple[str, ...]:
        return (self.kind, *self.path)

    @model_validator(mode="after")
    def validate_entry(self):
        if self.kind not in QUERIES or not self.path or self.path[0] not in ("public", "naiwa_ops"):
            raise ValueError("invalid catalog entry")
        lengths = {"schema": 1, "table": 2, "sequence": 2, "enum": 2}
        if self.kind == "grant":
            grants = {"schema": 5, "relation": 6, "enum": 6, "column": 7, "function": 7, "default": 7}
            if len(self.path) < 2 or len(self.path) != grants.get(self.path[1]):
                raise ValueError("invalid grant path")
        elif len(self.path) != lengths.get(self.kind, 3):
            raise ValueError("invalid object path")
        expected = FIELDS[self.kind]
        if not (expected.keys() - self.fields.keys()) <= ADDED_FIELDS.get(self.kind, set()):
            raise ValueError("missing catalog fields")
        for key, value in self.fields.items():
            if key not in expected or not isinstance(value, expected[key]):
                raise ValueError("invalid catalog field")
            if expected[key] is int and type(value) is not int:
                raise ValueError("invalid integer field")
            if key == "fk_triggers" and isinstance(value, list):
                if any(not re.fullmatch(r".+/[^/]+/[0-9]+/[OARD]", item, re.DOTALL) for item in value):
                    raise ValueError("invalid foreign key trigger")
            if key.endswith("_sha256") and value is not None:
                if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value):
                    raise ValueError("invalid definition digest")
        return self


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    format: Literal["naiwa-schema-v1"]
    captured_at: str
    postgres: str = Field(pattern=r"^\d+(\.\d+)*$")
    repository_heads: list[str] = Field(min_length=1)
    revisions: list[str]
    revision_status: Literal["ok", "absent", "denied", "empty", "invalid", "multiple"]
    objects: list[Entry]

    @model_validator(mode="after")
    def validate_snapshot(self):
        if datetime.fromisoformat(self.captured_at).tzinfo is None:
            raise ValueError("missing capture time zone")
        if self.revisions and not any(o.key == ("table", "public", "alembic_version") for o in self.objects):
            raise ValueError("missing version table")
        if len({o.key for o in self.objects}) != len(self.objects):
            raise ValueError("duplicate catalog entry")
        if any(not re.fullmatch(r"pg_[0-9]{4}", v) for v in self.revisions + self.repository_heads):
            raise ValueError("invalid revision")
        expected = {"ok": 1, "multiple": 2}.get(self.revision_status, 0)
        if min(2, len(self.revisions)) != expected:
            raise ValueError("inconsistent revision status")
        return self

    @property
    def aligned(self) -> bool:
        return self.revision_status == "ok" and self.revisions == self.repository_heads

    @property
    def incomplete(self) -> bool:
        return any(o.fields.keys() != FIELDS[o.kind].keys() for o in self.objects)

    @property
    def foreign_keys_for_review(self) -> list[list[str]]:
        # O (origin) and A (always) both enforce ordinary writes. Partitioned
        # foreign keys can distribute the triggers across several constraints.
        keys = []
        for entry in self.objects:
            if entry.kind != "constraint" or entry.fields["kind"] != "f":
                continue
            modes = entry.fields.get("fk_triggers")
            if isinstance(modes, list) and (not modes or any(not m.endswith(("/O", "/A")) for m in modes)):
                keys.append(entry.path)
        return keys

    @property
    def review_required(self) -> bool:
        return not self.aligned or self.incomplete or bool(self.foreign_keys_for_review)


def repository_heads() -> list[str]:
    config = Config(str(PROJECT / "backend" / "alembic.ini"))
    return sorted(ScriptDirectory.from_config(config).get_heads())


def revision(conn: Connection) -> tuple[str, list[str]]:
    # Only read the known Alembic table. A missing/denied revision must not look like a match.
    row = conn.exec_driver_sql("""
        SELECT c.relkind, a.attnum, has_schema_privilege(n.oid,'USAGE')
               AND has_column_privilege(c.oid, a.attnum, 'SELECT') AS readable,
               row_security_active(c.oid) AS filtered
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        LEFT JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='version_num'
            AND a.attnum > 0 AND NOT a.attisdropped
        WHERE n.nspname='public' AND c.relname='alembic_version'
    """).first()
    if row is None:
        return "absent", []
    if row.relkind != "r" or row.attnum is None:
        return "invalid", []
    if not row.readable:
        return "denied", []
    # An RLS policy may allow the version column, hide all rows, or fail on a
    # referenced object. Isolate permission errors so catalog reads can continue.
    try:
        with conn.begin_nested():
            versions = list(conn.exec_driver_sql(
                "SELECT version_num FROM ONLY public.alembic_version LIMIT 100"
            ).scalars())
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42501":
            raise
        return "denied", []
    if not versions:
        return ("denied" if row.filtered else "empty"), []
    if any(not isinstance(v, str) or not re.fullmatch(r"pg_[0-9]{4}", v) for v in versions):
        return "invalid", []
    return ("ok" if len(versions) == 1 else "multiple"), sorted(versions)


def capture(engine: Engine) -> Snapshot:
    if engine.dialect.name != "postgresql":
        raise ValueError("PostgreSQL required")
    with engine.connect() as conn, conn.begin():
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        # PostgreSQL deparses expressions using the caller's session settings.
        # Keep these local to the snapshot, including on pooled connections.
        conn.exec_driver_sql("SET LOCAL search_path = pg_catalog, pg_temp")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        conn.exec_driver_sql("SET LOCAL DateStyle = 'ISO, YMD'")
        conn.exec_driver_sql("SET LOCAL IntervalStyle = 'postgres'")
        conn.exec_driver_sql("SET LOCAL bytea_output = 'hex'")
        conn.exec_driver_sql("SET LOCAL extra_float_digits = 3")
        conn.exec_driver_sql("SET LOCAL quote_all_identifiers = off")
        conn.exec_driver_sql("SET LOCAL standard_conforming_strings = on")
        conn.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
        conn.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
        version = int(conn.exec_driver_sql("SHOW server_version_num").scalar_one())
        status, revisions = revision(conn)
        objects = []
        for kind, query in QUERIES.items():
            for row in conn.exec_driver_sql(CATALOG + query).mappings():
                fields = dict(row)
                path = fields.pop("path")
                for name in list(fields):
                    if name.endswith("_sql"):
                        value = fields.pop(name)
                        fields[name[:-4] + "_sha256"] = (
                            None if value is None else hashlib.sha256(value.encode("utf-8")).hexdigest()
                        )
                objects.append(Entry(kind=kind, path=path, fields=fields))
    return Snapshot.model_validate({
        "format": "naiwa-schema-v1", "captured_at": datetime.now(timezone.utc).isoformat(),
        "postgres": f"{version // 10000}.{version % 10000}", "repository_heads": repository_heads(),
        "revisions": revisions, "revision_status": status, "objects": sorted(objects, key=lambda o: o.key),
    })


def summary(snapshot: Snapshot) -> str:
    versions = ", ".join(snapshot.revisions) or snapshot.revision_status
    heads = ", ".join(snapshot.repository_heads)
    counts = Counter(o.kind for o in snapshot.objects)
    notice = "\n旧快照缺少检查字段，请用同一版本重新采集两侧快照。" if snapshot.incomplete else ""
    if keys := snapshot.foreign_keys_for_review:
        notice += f"\n需复核外键触发器（共 {len(keys)} 项，最多显示 30 项） {json.dumps(keys[:30], ensure_ascii=False)}"
    return (f"PostgreSQL {snapshot.postgres} | Database {versions} | Repository Head {heads}\n"
            + "  ".join(f"{name}={counts[name]}" for name in QUERIES) + notice)


def compare(source: Snapshot, target: Snapshot) -> dict:
    left, right = ({o.key: o for o in snap.objects} for snap in (source, target))
    changes = []
    for key in sorted(left.keys() | right.keys()):
        before, after = left.get(key), right.get(key)
        if before == after:
            continue
        action = "added" if not before else "removed" if not after else "changed"
        old, new = before.fields if before else {}, after.fields if after else {}
        fields = sorted(k for k in old.keys() | new.keys() if k not in old or k not in new or old[k] != new[k])
        changes.append({
            "action": action, "kind": key[0], "path": list(key[1:]),
            "scope": "operations" if key[1] == "naiwa_ops" else "application",
            "before": {k: old[k] for k in fields if k in old},
            "after": {k: new[k] for k in fields if k in new},
        })
    review = (source.review_required or target.review_required
              or source.revisions != target.revisions or bool(changes))
    return {
        "format": "naiwa-schema-diff-v1", "review_required": review,
        "source": {**source.model_dump(exclude={"objects"}), "incomplete": source.incomplete,
                   "foreign_keys_for_review": source.foreign_keys_for_review},
        "target": {**target.model_dump(exclude={"objects"}), "incomplete": target.incomplete,
                   "foreign_keys_for_review": target.foreign_keys_for_review},
        "changes": changes,
    }


MAX_SNAPSHOT_BYTES = 32 * 1024 * 1024


class SnapshotTooLarge(ValueError):
    """Snapshot exceeds the offline comparison limit."""


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate JSON field")
    return fields


def read_snapshot(path: Path) -> Snapshot:
    if not path.is_file():
        raise ValueError("invalid snapshot")
    with path.open("rb") as stream:
        payload = stream.read(MAX_SNAPSHOT_BYTES + 1)
    if len(payload) > MAX_SNAPSHOT_BYTES:
        raise SnapshotTooLarge
    data = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_fields)
    return Snapshot.model_validate(data)


def save(path: Path, document: dict) -> None:
    payload = (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if document["format"] != "naiwa-schema-diff-v1" and len(payload) > MAX_SNAPSHOT_BYTES:
        raise SnapshotTooLarge
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(payload)
        # Publish the complete private file only if the destination is still unused.
        os.link(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    print(f"已保存 {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="只读 PostgreSQL Schema Audit")
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("show", help="显示当前连接的结构摘要")
    export = commands.add_parser("export", help="保存结构快照，不覆盖已有文件")
    export.add_argument("path", nargs="?", type=Path)
    diff = commands.add_parser("compare", help="离线比较 source → target")
    diff.add_argument("source", type=Path)
    diff.add_argument("target", type=Path)
    diff.add_argument("--output", type=Path, help="保存完整 JSON 差异报告")
    for child in (live, export, diff):
        child.add_argument("--strict", action="store_true", help="需要复核时退出码为 2")
    args = parser.parse_args(argv)
    try:
        if args.command == "compare":
            source, target = read_snapshot(args.source), read_snapshot(args.target)
            report = compare(source, target)
            print(f"Source · {summary(source)}\nTarget · {summary(target)}")
            changes = report["changes"]
            for scope, title in (("application", "public"), ("operations", "naiwa_ops · 部署专用")):
                items = [c for c in changes if c["scope"] == scope]
                # Owner changes can produce hundreds of grants. Show structural changes first.
                items.sort(key=lambda c: c["kind"] == "grant")
                grants = sum(c["kind"] == "grant" for c in items)
                print(f"{title} · {len(items)} 项差异，其中 {grants} 项授权")
                for item in items[:30]:
                    identity = json.dumps(item["path"], ensure_ascii=False)
                    keys = sorted(item["before"].keys() | item["after"].keys())
                    print(f"  {item['action']} {item['kind']} {identity} ({', '.join(keys)})")
                if len(items) > 30:
                    print("  仅显示前 30 项，使用 --output 导出完整报告")
            if args.output:
                save(args.output, report)
            review = report["review_required"]
        else:
            engine = database()
            try:
                snapshot = capture(engine)
            finally:
                engine.dispose()
            print(summary(snapshot))
            for schema in ("public", "naiwa_ops"):
                tables = [o.path[1] for o in snapshot.objects if o.kind == "table" and o.path[0] == schema]
                print(f"{schema} · {json.dumps(tables, ensure_ascii=False)}")
            review = snapshot.review_required
            if args.command == "export":
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
                path = args.path or PROJECT / "storage" / "schema" / f"naiwa-schema-{stamp}.json"
                save(path, snapshot.model_dump())
        ok = "快照结构一致" if args.command == "compare" else "Revision 与仓库一致，结构差异需比较两份快照"
        print("REVIEW REQUIRED · 请复核版本与差异" if review else f"OK · {ok}")
        return 2 if review and args.strict else 0
    except FileExistsError:
        print("文件已存在，请使用新的文件名。", file=sys.stderr)
    except SQLAlchemyError:
        print("读取 PostgreSQL 失败，请检查连接、权限和超时设置。", file=sys.stderr)
    except SnapshotTooLarge:
        print("快照超过 32 MiB 上限。", file=sys.stderr)
    except (ValidationError, ValueError, OSError, RecursionError):
        print("请检查快照格式、文件路径、读写权限和 PostgreSQL 配置。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
