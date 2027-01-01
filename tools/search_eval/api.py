"""Replay the real search API in process, with Demo metadata and no model."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from runpy import run_module
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from unittest.mock import patch

if TYPE_CHECKING:
    from httpx import AsyncClient
    from sqlalchemy import Engine

ROOT = Path(__file__).resolve().parents[2]
PAGE = 40  # frontend/src/data/pictures.ts
MODES = {
    "text": "mode=text&sort=relevance",
    "hybrid": "mode=hybrid&sort=relevance（无模型回退）",
    "legacy": "仅 q 和显式筛选，单次请求",
    "planSearch": "提交态逐步查询至首个非空，排除额外筛选",
}


def populate(engine: Engine, library: dict) -> None:
    from app.models import ArchiveItem, Series, Tag
    from app.services.labels import set_labels
    from sqlalchemy import update
    from sqlalchemy.orm import Session

    stamp = datetime.fromisoformat(library["addedOn"])
    with Session(engine) as db, db.begin():
        for row in library["pictures"]:
            # Metadata only. Placeholder digests and dimensions never refer to files.
            item = ArchiveItem(
                id=row["id"], name=row["name"], likes=row["likes"], legacy_likes=row["likes"],
                sha256=f"{row['id']:064x}", extension="jpg", width=10, height=10, file_size=10,
                created_at=stamp,
            )
            set_labels(db, item, row["tag"], row["series"])
            item.updated_at = stamp
            db.add(item)
            db.flush()
        for label in (Tag, Series):
            db.execute(update(label).values(created_at=stamp))


async def search(api: AsyncClient, steps: list[dict]) -> dict:
    """As in usePictures, keep the first nonempty page. The full fixture fits."""
    for index, params in enumerate(steps, 1):
        response = await api.get("memes", params={**params, "limit": PAGE})
        response.raise_for_status()
        page = response.json()
        ids = [picture["id"] for picture in page["data"]]
        if page["next_cursor"] is not None or page["total"] != len(ids):
            raise ValueError("需要完整的一页结果")
        if ids or index == len(steps):
            return {"ids": ids, "requests": steps[:index]}
    raise ValueError("计划至少需要一步")


def plan(queries: list[str], names: dict) -> list[list[dict]]:
    return json.loads(subprocess.check_output(
        ["node", str(Path(__file__).with_name("plans.mjs"))],
        input=json.dumps({"queries": queries, "names": names}).encode(),
    ))


async def replay(api: AsyncClient, cases: list[dict], results: dict) -> None:
    names = await api.get("categories")
    names.raise_for_status()
    queries = [case["q"] for case in cases if not case.get("filters")]
    plans = await asyncio.to_thread(plan, queries, names.json())
    if len(plans) != len(queries):
        raise ValueError("查询规划数量不符")
    planned = iter(plans)
    for case in cases:
        key = case["id"]
        params = {"q": case["q"], **case.get("filters", {})}
        for mode in ("text", "hybrid"):
            step = {**params, "mode": mode, "sort": "relevance"}
            results[mode][key] = await search(api, [step])
        results["legacy"][key] = await search(api, [params])
        if not case.get("filters"):
            results["planSearch"][key] = await search(api, next(planned))


async def measure(library: dict, cases: list[dict]) -> dict:
    from httpx import ASGITransport, AsyncClient

    # Guard even the module-level app created on first import of app.main.
    results: dict[str, dict] = {mode: {} for mode in MODES}
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    with (
        TemporaryDirectory() as tmp,
        patch.dict(os.environ, env, clear=True),
        patch.object(sys, "path", [str(ROOT / "backend"), *sys.path]),
        patch("socket.socket.connect", side_effect=AssertionError("仅允许进程内查询")),
        patch("app.database.dotenv_values", return_value={}),
    ):
        # Keep PROJECT intact for modules importing it by value. On first use, do
        # not cache app.main.app with the evaluation's empty configuration.
        loaded = sys.modules.get("app.main")
        create_app = loaded.create_app if loaded is not None else run_module("app.main")["create_app"]

        from app.services.finder import Finder
        from tests.stores import store

        # Up to six requests per case. Keep each private store within SEARCH's 60 requests.
        for offset in range(0, len(cases), 10):
            root = Path(tmp) / str(offset)
            with store(root) as engine:
                if engine.dialect.name != "sqlite":
                    raise RuntimeError("需要隔离的 SQLite fixture")
                populate(engine, library)
                app = create_app(root, engine=engine)
                if not isinstance(app.state.finder, Finder) or app.state.finder.url:
                    raise RuntimeError("需要停用模型")
                async with app.router.lifespan_context(app), AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://127.0.0.1/api/v1/",
                    trust_env=False,
                ) as api:
                    await replay(api, cases[offset:offset + 10], results)
    return results
