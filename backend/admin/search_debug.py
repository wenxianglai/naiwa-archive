"""Explain a single advanced search against the same snapshot as its results."""
from pathlib import Path
from time import perf_counter
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import model_validator
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import begin_request
from app.models import ArchiveItem as Item
from app.schemas.archive import SearchQuery, Sort
from app.services.archive import Archive, InvalidCursor
from app.services.hybrid_search import HybridFinder, configured_finder
from app.services.search import Ranking, model_input, parse, suggestion_key


class DebugQuery(SearchQuery):
    mode: Literal["legacy", "text", "hybrid"] = "text"
    sort: Sort = "relevance"

    @model_validator(mode="after")
    def advanced_only(self):
        if self.mode == "legacy" or not (self.q or self.ask):
            raise ValueError("请提供 q 或 ask，并使用 text 或 hybrid 模式")
        return self


def model_results(query: DebugQuery) -> tuple[str, list[str]]:
    prompt = model_input(query)
    if not prompt:
        return "skipped", []
    finder = configured_finder()
    if isinstance(finder, HybridFinder):
        try:
            return "local", finder(prompt)
        finally:
            finder.model.close()
    if not finder.url:
        return "disabled", []
    return "http", finder(prompt)


def explain(db: Session, ranking: Ranking, ids: list[int]) -> dict[int, dict]:
    """Only fetch supporting evidence for the requested page, never file paths or hashes."""
    scores = ranking.scores.c
    details: dict[int, dict] = {}
    rows = ranking.stmt.with_only_columns(
        Item.id, scores.points, scores.quality, scores.gap, ranking.count, ranking.popularity, ranking.relevance
    ).where(Item.id.in_(ids))
    for key, points, quality, gap, count, bonus, relevance in db.execute(rows):
        details[key] = dict(text_match=points is not None, tier=quality, gap=gap,
                            likes_bonus=bonus if points is not None else 0,
                            score=round(float(relevance) / count, 2), matches=[])
    hits = ranking.hits
    fields = {100: "name", 95: "tag", 90: "series"}
    evidence = select(hits).where(hits.c.id.in_(ids)).order_by(
        hits.c.term, hits.c.points.desc(), hits.c.value)
    for row in db.execute(evidence):
        details[row.id]["matches"].append(dict(term=row.term, field=fields[row.exact],
                                               value=row.value, points=row.points))
    return details


def run(root: Path, engine: Engine, query: DebugQuery) -> dict:
    started = perf_counter()
    source, found = model_results(query)
    text = query.q or query.ask or ""
    words = parse(text)
    with Session(engine) as db:
        begin_request(db, write=False)
        page, ranking, model_ids = Archive(db, root, None).search_core(query, found)
        ids = [item.id for item in page.data]
        evidence = explain(db, ranking, ids) if ranking and ids else {}
        positions = {key: index for index, key in enumerate(model_ids, 1)}
        results = [dict(id=item.id, name=item.name, likes=item.likes, model_rank=positions.get(item.id),
                        **evidence.get(item.id, {})) for item in page.data]
    return dict(query=text, normalized=suggestion_key(text), number=words.number, sort=query.sort,
                tokens=list(ranking.match.terms) if ranking else [],
                strategy=ranking.match.strategy if ranking else ("id" if words.number is not None else "empty"),
                model=dict(source=source, candidates=len(found), visible=len(model_ids)),
                total=page.total, next_cursor=page.next_cursor, data=results,
                elapsed_ms=round((perf_counter() - started) * 1000, 2))


def routes(root: Path, engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.post("/checks/search")
    def inspect(query: DebugQuery):
        try:
            return run(root, engine, query)
        except InvalidCursor as exc:
            raise HTTPException(422, "Cursor 已失效，请重新搜索") from exc

    return router
