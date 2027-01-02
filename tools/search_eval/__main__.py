"""python -B -m tools.search_eval"""
import argparse
import asyncio
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.metadata_quality.check import unique_keys

from .api import MODES, PAGE, ROOT, measure
from .metrics import changes, score, validate

# Review judgments before accepting changes to the underlying pictures or their order.
DEMO_SHA256 = "0109a87311d313e3debca7331f2492a900fc0378b3c1366524ded40b0c3b92f7"
COMMAND = "python -X utf8 -B -m tools.search_eval"


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def digest(data: object) -> str:
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inputs() -> tuple[dict, dict]:
    source = read(ROOT / "frontend/demo/library.json")
    library = {k: source[k] for k in ("pictures", "addedOn")}
    ids = [picture["id"] for picture in library["pictures"]]
    if digest(library) != DEMO_SHA256 or len(ids) != PAGE:
        raise ValueError("Demo 元数据已变化，请先复核标注和分页")
    cases = read(Path(__file__).with_name("cases.json"))
    validate(cases, set(ids))
    return library, {
        "protocol": 1, "modes": MODES, "limit": PAGE, "model": "text-only",
        "pictures": ids, "addedOn": library["addedOn"], "demo_sha256": digest(library),
        "cases": cases, "cases_sha256": digest(cases),
    }


def evaluate(dataset: dict, answers: dict) -> dict:
    if set(answers) != set(MODES):
        raise ValueError("缺少或增加了查询模式")
    return {
        mode: score(
            [c for c in dataset["cases"] if mode != "planSearch" or not c.get("filters")],
            answers[mode], set(dataset["pictures"]),
        )
        for mode in MODES
    }


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def run() -> dict:
    library, dataset = inputs()
    revision = git("rev-parse", "--verify", "HEAD")
    dirty = bool(git("status", "--porcelain", "--", "backend/app", "backend/tests/stores.py",
                     "frontend/demo/library.json", "frontend/src/data/search.ts", "tools/search_eval"))
    answers = asyncio.run(measure(library, dataset["cases"]))
    return {
        "git_sha": revision, "dirty": dirty, "dataset": dataset, "command": COMMAND,
        "results": evaluate(dataset, answers),
    }


def summary(group: dict) -> str:
    pos, neg = group["positive"], group["negative"]

    def fraction(count: int, total: int) -> str:
        return f"{count}/{total}" if total else "—"

    mrr = f"{group['mrr10']:.4f}" if pos else "—"
    return " | ".join([
        str(pos), str(neg), fraction(group["hit1"], pos), fraction(group["hit5"], pos), mrr,
        fraction(group["unexpected_zero"], pos), fraction(group["false_positive"], neg),
    ])


def names(keys: list[str]) -> str:
    return ", ".join(keys) or "无"


def heading(report: dict) -> str:
    return report["git_sha"] + (" (工作区有改动)" if report["dirty"] else "")


def display(report: dict) -> None:
    data = report["dataset"]
    print(f"Git {heading(report)}\n{report['command']}")
    print(f"Demo {len(data['pictures'])} 张 {data['addedOn']} SHA256 {data['demo_sha256']}")
    print(f"样例 {len(data['cases'])} 条 SHA256 {data['cases_sha256']}")
    print("SQLite · text-only · 未测模型相关性 · 单次运行无退化对照")
    for mode, result in report["results"].items():
        print(f"\n{mode} · {MODES[mode]}")
        print("意图 | 有答案 | 预期空 | Hit@1 | Hit@5 | MRR@10 | 意外空 | 误命中")
        groups = {"全部": result["total"], "无筛选": result["unfiltered"], **result["intents"]}
        for intent, group in groups.items():
            print(intent, "|", summary(group))
        rows = result["rows"]
        print("未中首位", names([f"{k}({r['rank'] or '未中'})" for k, r in rows.items()
                              if not r["empty"] and r["rank"] != 1]))
        print("意外空", names([k for k, r in rows.items() if not r["empty"] and not r["ids"]]))
        print("误命中", names([k for k, r in rows.items() if r["empty"] and r["ids"]]))


def compare(before: dict, after: dict) -> None:
    data = before["dataset"]
    if (digest(data) != digest(after["dataset"]) or data["protocol"] != 1 or data["modes"] != MODES
            or data["cases_sha256"] != digest(data["cases"])):
        raise ValueError("数据集、查询条件或标注版本不同，拒绝比较")
    validate(data["cases"], set(data["pictures"]))
    # Recompute from stored IDs. Ignore precomputed ranks and aggregates in the files.
    old, new = [evaluate(data, {m: result["rows"] for m, result in report["results"].items()})
                for report in (before, after)]
    print(f"{heading(before)} → {heading(after)}")
    print("有答案 | 预期空 | Hit@1 | Hit@5 | MRR@10 | 意外空 | 误命中")
    for mode in MODES:
        delta = changes(old[mode]["rows"], new[mode]["rows"], len(data["pictures"]))
        print(f"\n{mode}\n旧 {summary(old[mode]['total'])}\n新 {summary(new[mode]['total'])}")
        print("排名下降（前五）", names([f"{k}({a}→{b or '未中'})"
                                     for _, k, a, b in delta["drops"][:5]]))
        print("新增意外空", names(delta["new_zeros"]))
        print("新增误命中", names(delta["new_false_positives"]))


def main() -> None:
    parser = argparse.ArgumentParser(description="离线搜索相关性评测")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--json", action="store_true", help="向标准输出写入可比较的完整 JSON")
    options.add_argument("--compare", nargs=2, type=Path, metavar=("OLD", "NEW"), help="比较两次 JSON 输出")
    args = parser.parse_args()
    try:
        if args.compare:
            compare(read(args.compare[0]), read(args.compare[1]))
        elif args.json:
            print(json.dumps({**run(), "command": COMMAND + " --json"}, ensure_ascii=False, indent=2))
        else:
            display(run())
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
