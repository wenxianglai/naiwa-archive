"""Small, untimed checks for the opt-in gallery benchmark."""
import pytest

from app.schemas.archive import SearchQuery
from app.services.archive import Archive
from benchmarks import cloud_queries as bench
from tests.cloud_support.gallery import gallery as gallery, local_postgres as local_postgres, project as project


def test_query_pages_and_read_counts(gallery):
    with bench.dataset(gallery, bench.BASE) as (root, engine, user_id):
        pages = {}
        for name, _, page, count, plans in bench.checked_pages(root, engine, user_id, bench.BASE):
            assert count == (1 if name.endswith("_first") else 2)
            assert len(plans) == (count if engine.name == "postgresql" else 0)
            assert all(plan["nodes"][plan["root"]] >= 1 for plan in plans)
            pages[name] = [row.id for row in page.data]
        assert pages == {
            "list_first": [22, 21, 20, 19], "list_cursor": [16, 15, 14, 13],
            "text_first": [22, 21, 15, 9], "text_cursor": [3, 19, 16, 13],
            "tags_first": [22, 21, 16, 10], "tags_cursor": [9, 4],
            "favorites_first": [2, 21, 20, 15], "favorites_cursor": [14, 9, 8, 3],
            "ranking_first": [21, 15, 9, 3], "ranking_cursor": [22, 20, 14, 8],
        }


def test_read_guard(gallery, monkeypatch):
    def attempt_write(archive, query):
        conn = archive.db.connection()
        if conn.dialect.name == "postgresql":
            assert conn.exec_driver_sql("SELECT current_setting('transaction_read_only')").scalar_one() == "on"
        else:
            assert conn.exec_driver_sql("SELECT query_only FROM pragma_query_only").scalar_one() == 1
        conn.exec_driver_sql("UPDATE memes SET likes=0 WHERE FALSE")

    monkeypatch.setattr(Archive, "search", attempt_write)
    with gallery(seed=bench.SEED) as (root, engine), pytest.raises(AssertionError, match="Unexpected operation"):
        bench.read(root, engine, None, SearchQuery.model_validate({}))


def test_read_rejects_another_pooled_connection(gallery, monkeypatch):
    search = Archive.search
    caught = []

    def extra_read(archive, query):
        page = search(archive, query)
        try:
            with archive.db.get_bind().connect() as other:
                other.exec_driver_sql("SELECT 1")
        except AssertionError as exc:
            caught.append(exc)  # Even if a helper swallows the error, discard the sample.
        return page

    with gallery(seed=bench.SEED) as (root, engine):
        # Two existing pool entries distinguish a checkout from a new DBAPI connection.
        with engine.connect(), engine.connect():
            pass
        query = SearchQuery.model_validate({})
        samples: list[int] = []
        with monkeypatch.context() as patch:
            patch.setattr(Archive, "search", extra_read)
            with pytest.raises(AssertionError, match="Additional connection"):
                bench.read(root, engine, None, query, samples=samples)
        assert len(caught) == 1 and not samples
        assert engine.pool.checkedout() == 0
        _, count, _ = bench.read(root, engine, None, query)
        assert count == 1


def test_plan_summary_and_nearest_rank():
    scan = {"Node Type": "Seq Scan", "Filter": "secret", "Relation Name": "private"}
    plan = {"Node Type": "Sort", "Sort Key": ["sensitive"], "Plans": [scan, scan],
            "Plan Rows": 2, "Total Cost": 1.5}
    assert bench.plan_summary(plan) == {
        "root": "Sort", "estimated_rows": 2, "total_cost": 1.5, "nodes": {"Sort": 1, "Seq Scan": 2},
    }
    assert bench.percentiles([i * 1_000_000 for i in range(20, 0, -1)]) == {"p50_ms": 10, "p95_ms": 19}


def test_unbounded_size_refused_before_setup():
    with pytest.raises(ValueError, match="gallery size"), bench.dataset(None, 10**9):
        pytest.fail("Unexpected dataset")
