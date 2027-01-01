"""Synthetic rankings exercise reporting. Product scores are never CI thresholds."""
import asyncio
import os
from copy import deepcopy

import pytest
from httpx import AsyncClient, HTTPStatusError, MockTransport, Response

from tools.search_eval.__main__ import compare, evaluate, inputs, summary
from tools.search_eval.api import MODES, ROOT, measure, search
from tools.search_eval.metrics import changes, judge, metrics, score, validate


def result(*ids: int, empty: bool = False) -> dict:
    case = {"relevant": [] if empty else [1], "empty": empty}
    return judge(case, {"ids": list(ids)})


def test_cutoffs_and_denominators():
    # Ranks 1, 5, 6, 10, 11, missing. Only the last case has zero candidates.
    rows = [result(*range(2, rank + 1), 1) for rank in (1, 5, 6, 10, 11)] + [result()]
    group = metrics([*rows, result(empty=True), result(2, 3, empty=True)])
    assert group == {
        "positive": 6, "negative": 2, "hit1": 1, "hit5": 2,
        "mrr10": pytest.approx((1 + 1/5 + 1/6 + 1/10) / 6),
        "unexpected_zero": 1, "false_positive": 1,
    }


def test_empty_groups():
    assert metrics([])["mrr10"] is None
    assert summary(metrics([result(empty=True)])) == "0 | 1 | — | — | — | — | 0/1"
    assert summary(metrics([result()])) == "1 | 0 | 0/1 | 0/1 | 0.0000 | 1/1 | —"


def test_tied_scores_keep_api_order_and_first_unique_occurrence():
    assert result(2, 1)["rank"] == 2
    assert result(1, 2)["rank"] == 1
    row = judge({"relevant": [1, 4], "other": [3], "empty": False}, {"ids": [3, 3, 2, 4, 4, 1]})
    assert row["rank"] == 3
    assert row["duplicates"] == [3, 4]
    assert row["unjudged"] == [2]
    assert row["irrelevant"] == [3]
    assert metrics([result(2)])["unexpected_zero"] == 0


def test_regression_in_synthetic_rankings_only():
    before = {"a": result(1, 2, 3, 4, 5, 6), "b": result(1), "c": result(empty=True)}
    after = {"a": result(2, 3, 4, 5, 6, 1), "b": result(), "c": result(4, empty=True)}
    assert changes(before, after, 6) == {
        "drops": [(6, "b", 1, None), (5, "a", 1, 6)],
        "new_zeros": ["b"], "new_false_positives": ["c"],
    }
    assert metrics(list(before.values()))["hit5"] == 2
    assert metrics(list(after.values()))["hit5"] == 0
    assert not changes(before, before, 6)["drops"]


def test_snapshot_checks(capsys):
    _, data = inputs()
    answers: dict = {
        mode: {c["id"]: {"ids": []} for c in data["cases"] if mode != "planSearch" or not c.get("filters")}
        for mode in MODES
    }
    report: dict = {"dataset": data, "git_sha": "test", "dirty": False, "results": evaluate(data, answers)}
    compare(report, report)
    assert "排名下降（前五） 无" in capsys.readouterr().out
    for field in ("demo_sha256", "cases_sha256", "model"):
        changed = deepcopy(report)
        changed["dataset"][field] = "different"
        with pytest.raises(ValueError, match="拒绝比较"):
            compare(report, changed)
    broken = deepcopy(report)
    del broken["results"]["text"]["rows"]["sea"]
    with pytest.raises(ValueError, match="样例集合"):
        compare(report, broken)
    for value in (3.0, "3", True):
        broken = deepcopy(report)
        broken["results"]["text"]["rows"]["sea"]["ids"] = [value]
        with pytest.raises(ValueError, match="图库外"):
            compare(report, broken)


def test_bad_judgments_and_unknown_picture():
    case = {"id": "x", "q": "树", "intent": "片段", "why": "找树", "empty": False, "relevant": [1]}
    for bad in ([case, case], [{**case, "empty": True}], [{**case, "other": [1]}]):
        with pytest.raises(ValueError):
            validate(bad, {1})
    for value in (9, True, 1.0):
        with pytest.raises(ValueError, match="图库外"):
            score([case], {"x": {"ids": [value]}}, {1})


def test_first_nonempty_and_http_errors():
    steps = [{"q": "甲"}, {"q": "乙"}, {"q": "丙"}]
    responses = iter([
        Response(200, json={"data": [], "next_cursor": None, "total": 0}),
        Response(200, json={"data": [{"id": 1}], "next_cursor": None, "total": 1}),
        Response(429),
    ])

    async def check():
        transport = MockTransport(lambda _: next(responses))
        async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            assert await search(client, steps) == {"ids": [1], "requests": steps[:2]}
            with pytest.raises(HTTPStatusError):
                await search(client, steps)

    asyncio.run(check())


def test_isolated_api_and_submitted_plan(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "backend"))
    from app import database

    def forbidden(*args, **kwargs):
        raise AssertionError("读取了本机配置")

    monkeypatch.setattr(database, "dotenv_values", forbidden)
    monkeypatch.setattr(database, "database_url", forbidden)
    monkeypatch.setenv("NAIWA_TEST_POSTGRES", "1")
    monkeypatch.setenv("NAIWA_SEARCH_URL", "invalid")
    monkeypatch.setenv("NAIWA_SEARCH_MODELS", "invalid")
    monkeypatch.setenv("NAIWA_ORIGINS", "invalid")
    library, data = inputs()
    cases = [c for c in data["cases"] if c["id"] in {"sea", "code", "laugh-old"}]
    rows = asyncio.run(measure(library, cases))
    assert os.environ["NAIWA_TEST_POSTGRES"] == "1"
    assert rows["hybrid"]["sea"]["ids"] == rows["text"]["sea"]["ids"] == [3]
    assert rows["planSearch"]["code"]["requests"] == [{"q": "ＮＷ－０００００４"}, {"q": "000004"}]
    assert rows["planSearch"]["code"]["ids"] == [4]
    assert "laugh-old" in rows["legacy"] and "laugh-old" not in rows["planSearch"]
