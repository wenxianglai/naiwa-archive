"""Compare logical archive state within one Postgres snapshot. No account data in reports."""
from collections import Counter
from collections.abc import Iterator
from hashlib import sha256
from pathlib import PurePosixPath
import re

from sqlalchemy.engine import Connection

from admin.inbox import PICTURE_SUFFIXES, REASONS, REJECTED
from app.services.ingest import reserved_media

# New revisions must first exercise the full round trip with their own schema.
GIF_REVISIONS = ("pg_0020",)
INTERACTION_REVISIONS = ("pg_0017", "pg_0018", "pg_0019", *GIF_REVISIONS)
AVATAR_REVISIONS = ("pg_0011", *INTERACTION_REVISIONS)
ACCOUNT_REVISIONS = ("pg_0009", *AVATAR_REVISIONS)
SUPPORTED_REVISIONS = ("pg_0008", *ACCOUNT_REVISIONS)

# All identifiers here are fixed by the application, never supplied by a manifest.
ORDER = {
    "memes": "id", "tags": "id", "series": "id", "meme_tags": "meme_id, tag_id",
    "restore_sources": "sha256", "avatars": "id", "user_likes": "user_id, meme_id",
    "meme_merges": "id", "meme_merge_likes": "merge_id, user_id",
}
ORDER_0009 = {
    **ORDER, "restore_sources": 'sha256 COLLATE "C"',
    "users": "id", "sessions": 'token_hash COLLATE "C"', "auth_throttles": 'bucket_hash COLLATE "C"',
    "visitors": 'visitor_hash COLLATE "C"', "visitor_likes": 'visitor_hash COLLATE "C", meme_id',
    "similar_memes": "meme_id, similar_id", "duplicate_candidates": "id",
}
ORDER_0017 = {
    **ORDER_0009,
    "comments": "id", "comment_votes": "comment_id, user_id", "notifications": "id", "submissions": "id",
}


def inbox_files(sums: dict[str, str], *, gifs: bool = True) -> Iterator[tuple[PurePosixPath, str, str]]:
    """Only physical copies that participate in the admin queue for this revision."""
    for key, digest in sums.items():
        if not key.startswith("inbox/"):
            continue
        path = PurePosixPath(key)
        if path.name.startswith(".") or path.suffix.lower() not in PICTURE_SUFFIXES:
            continue
        if not gifs and path.suffix.lower() == ".gif":
            continue
        if len(path.parts) == 2:
            yield path, digest, "waiting"
        elif len(path.parts) == 4 and path.parts[1] == REJECTED and path.parts[2] in REASONS:
            yield path, digest, "rejected"


def queue(sums: dict[str, str], db: Connection | None, *, gifs: bool = True) -> dict[str, str]:
    """Same precedence as Local Admin, based on verified bytes. Count physical copies separately."""
    accepted: set[str] = set()
    if db is not None:
        accepted.update(db.exec_driver_sql("SELECT sha256 FROM public.memes UNION "
                                           "SELECT sha256 FROM public.restore_sources").scalars())
        accepted.update(db.execute(reserved_media()).scalars())
        replaced = set(db.exec_driver_sql("""
            SELECT coalesce(media_owner_id, id) FROM public.memes WHERE media_version IS NOT NULL
            UNION (SELECT id FROM public.memes EXCEPT SELECT coalesce(media_owner_id, id) FROM public.memes)
        """).scalars())
        for key, digest in sums.items():
            match = re.fullmatch(r"media/original/([0-9]+)(?:-[0-9a-f]{32})?\.(?:jpg|png|gif)", key)
            if match and int(match[1]) in replaced and (gifs or not key.endswith(".gif")):
                accepted.add(digest)

    entries: dict[str, str] = {}
    for _, digest, state in inbox_files(sums, gifs=gifs):
        if state == "waiting" or digest not in entries:
            entries[digest] = state
    for digest in accepted.intersection(entries):
        entries[digest] = "accepted"
    return entries


def capture(db: Connection | None, sums: dict[str, str], revision: str | None = None,
            *, legacy_inbox: bool = False) -> dict:
    """Build the same comparison fields at backup time and inside the isolated target."""
    # Old Inbox-only bundles have no schema revision. Their v1 baseline ignored .gif.
    gifs = not legacy_inbox if db is None else revision in GIF_REVISIONS
    states = Counter(queue(sums, db, gifs=gifs).values())
    counts = {state: states[state] for state in ("waiting", "rejected", "accepted")}
    result: dict = {"version": 1, "counts": counts}
    if db is None:
        if gifs:
            result["version"] = 3
        return result

    db.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    published, deleted, merged, likes, legacy = db.exec_driver_sql("""
        SELECT count(*) FILTER (WHERE deleted_at IS NULL AND merged_into_id IS NULL),
               count(deleted_at), count(merged_into_id), coalesce(sum(likes),0), coalesce(sum(legacy_likes),0)
        FROM public.memes
    """).one()
    counts.update(published=published, deleted=deleted, merged=merged, likes=likes, legacy_likes=legacy)
    if revision in ACCOUNT_REVISIONS:
        result["version"] = 2
        order_by = ORDER_0017 if revision in INTERACTION_REVISIONS else ORDER_0009
        db.exec_driver_sql("SET LOCAL bytea_output = 'hex'")
    else:
        order_by = ORDER
        counts["users"] = db.exec_driver_sql("SELECT count(*) FROM public.users").scalar_one()
    fingerprints = {}
    for table, order in order_by.items():
        digest = sha256()
        count = 0
        # Stream in primary-key order. Only aggregate hashes and counts leave this function.
        rows = db.exec_driver_sql(f"SELECT to_jsonb(t)::text FROM public.{table} AS t ORDER BY {order}",
                                  execution_options={"yield_per": 500})
        for value, in rows:
            digest.update(value.encode("utf-8") + b"\n")
            count += 1
        counts[table] = count
        fingerprints[table] = digest.hexdigest()
    result["fingerprints"] = fingerprints
    return result


def differences(expected: dict, actual: dict) -> list[str]:
    """Pure comparison shared by the local drill and future target adapters."""
    if (not isinstance(expected, dict) or type(expected.get("version")) is not int
            or expected["version"] != actual["version"] or set(expected) != set(actual)):
        return ["verification_version"]
    errors = []
    for section in ("counts", "fingerprints"):
        if section not in actual:
            continue
        if not isinstance(expected[section], dict) or set(expected[section]) != set(actual[section]):
            errors.append(section)
            continue
        for field, value in sorted(actual[section].items()):
            before = expected[section][field]
            if type(before) is not type(value) or before != value:
                errors.append(f"{section}.{field}")
    return errors


def check_database(db: Connection, revision: str) -> list[str]:
    errors = []
    if db.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() != revision:
        errors.append("revision")
    if db.exec_driver_sql("""
        SELECT 1 FROM public.memes m LEFT JOIN (
            SELECT meme_id, count(*) AS votes FROM public.user_likes GROUP BY meme_id
        ) l ON l.meme_id=m.id WHERE m.likes <> m.legacy_likes + coalesce(l.votes,0) LIMIT 1
    """).first():
        errors.append("likes")
    if db.exec_driver_sql("""
        SELECT 1 FROM public.memes m LEFT JOIN public.memes t ON t.id=m.merged_into_id
        WHERE m.merged_into_id IS NOT NULL AND (t.id IS NULL OR t.merged_into_id IS NOT NULL)
        UNION ALL
        SELECT 1 FROM public.memes WHERE merged_into_id IS NOT NULL AND NOT EXISTS (
            SELECT FROM public.meme_merges h WHERE h.source_id=memes.id
            AND h.target_id=memes.merged_into_id AND h.undone_at IS NULL)
        UNION ALL
        SELECT 1 FROM public.meme_merges h LEFT JOIN public.memes s ON s.id=h.source_id
        WHERE h.undone_at IS NULL AND s.merged_into_id IS DISTINCT FROM h.target_id
        LIMIT 1
    """).first():
        errors.append("merge_link")
    if db.exec_driver_sql("""
        SELECT 1 FROM pg_constraint WHERE connamespace='public'::regnamespace
        AND contype='f' AND NOT convalidated LIMIT 1
    """).first():
        errors.append("unvalidated_foreign_key")

    # Read the sequence state, never consume or reset an ID.
    tables = ["memes", "users", "tags", "series", "avatars", "duplicate_candidates", "meme_merges"]
    if revision in INTERACTION_REVISIONS:
        tables.extend(("comments", "notifications", "submissions"))
    for table in tables:
        seq = db.exec_driver_sql(f"SELECT pg_get_serial_sequence('public.{table}', 'id')").scalar_one()
        if not seq or not re.fullmatch(r"public\.[a-z0-9_]+", seq):
            errors.append("sequence." + table)
            continue
        last, called, maximum, step, ceiling, cycle = db.exec_driver_sql(f"""
            SELECT last_value, is_called, (SELECT coalesce(max(id),0) FROM public.{table}),
                   seqincrement, seqmax, seqcycle
            FROM {seq}, pg_sequence WHERE seqrelid='{seq}'::regclass
        """).one()
        upcoming = last + step if called else last
        if cycle or step <= 0 or not maximum < upcoming <= ceiling:
            errors.append("sequence." + table)
    return errors
