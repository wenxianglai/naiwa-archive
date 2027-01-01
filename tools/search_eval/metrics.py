"""Score returned positions without re-ranking candidates."""
from collections import Counter


def known(values: list, ids: set[int]) -> bool:
    return isinstance(values, list) and all(type(v) is int and v in ids for v in values)


def validate(cases: list[dict], ids: set[int]) -> None:
    seen: set[str] = set()
    queries = set()
    for case in cases:
        key = case["id"]
        if not isinstance(key, str) or not key or key in seen or not all(
            case[k].strip() for k in ("q", "intent", "why")
        ):
            raise ValueError(f"样例 ID 重复或字段为空 {key}")
        seen.add(key)
        filters = case.get("filters", {})
        if set(filters) - {"tag", "series"}:
            raise ValueError(f"筛选仅支持 tag 和 series {key}")
        query = (case["q"], filters.get("tag"), filters.get("series"))
        if query in queries:
            raise ValueError(f"重复查询 {key}")
        queries.add(query)
        judged = case["relevant"] + case.get("other", [])
        if (type(case["empty"]) is not bool or case["empty"] == bool(case["relevant"])
                or len(judged) != len(set(judged)) or not known(judged, ids)):
            raise ValueError(f"相关性标注冲突或编号不在库内 {key}")


def judge(case: dict, answer: dict) -> dict:
    # API order breaks ties. usePictures keeps the first occurrence of each ID.
    counts = Counter(answer["ids"])
    targets = set(case["relevant"])
    others = counts.keys() if case["empty"] else set(case.get("other", []))
    rank = next((i for i, key in enumerate(counts, 1) if key in targets), None)
    return {
        **answer, "rank": rank, "empty": case["empty"],
        "irrelevant": [key for key in counts if key in others],
        "unjudged": [key for key in counts if key not in targets and key not in others],
        "duplicates": [key for key, count in counts.items() if count > 1],
    }


def metrics(rows: list[dict]) -> dict:
    positives = [r for r in rows if not r["empty"]]
    negatives = [r for r in rows if r["empty"]]
    ranks = [r["rank"] for r in positives if r["rank"] is not None]
    return {
        "positive": len(positives), "negative": len(negatives),
        "hit1": ranks.count(1), "hit5": sum(rank <= 5 for rank in ranks),
        "mrr10": sum(1 / r for r in ranks if r <= 10) / len(positives) if positives else None,
        "unexpected_zero": sum(not r["ids"] for r in positives),
        "false_positive": sum(bool(r["ids"]) for r in negatives),
    }


def score(cases: list[dict], answers: dict, ids: set[int]) -> dict:
    if set(answers) != {c["id"] for c in cases}:
        raise ValueError("返回的样例集合不符")
    rows = {}
    for case in cases:
        key = case["id"]
        if not known(answers[key]["ids"], ids):
            raise ValueError(f"结果包含图库外编号 {key}")
        rows[key] = judge(case, answers[key])
    intents = sorted({case["intent"] for case in cases})
    return {
        "rows": rows, "total": metrics(list(rows.values())),
        "unfiltered": metrics([rows[c["id"]] for c in cases if not c.get("filters")]),
        "intents": {
            intent: metrics([rows[c["id"]] for c in cases if c["intent"] == intent])
            for intent in intents
        },
    }


def changes(before: dict, after: dict, size: int) -> dict:
    if before.keys() != after.keys():
        raise ValueError("两份报告样例集合不同")
    drops = []
    zeros = []
    errors = []
    for key, old in before.items():
        new = after[key]
        if old["empty"]:
            if not old["ids"] and new["ids"]:
                errors.append(key)
            continue
        if old["ids"] and not new["ids"]:
            zeros.append(key)
        # Missing from the complete result ranks behind every item in the fixture.
        loss = (new["rank"] or size + 1) - (old["rank"] or size + 1)
        if loss > 0:
            drops.append((loss, key, old["rank"], new["rank"]))
    drops.sort(key=lambda change: (-change[0], change[1]))
    return {"drops": drops, "new_zeros": zeros, "new_false_positives": errors}
