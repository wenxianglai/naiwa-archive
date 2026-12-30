"""同一应用的并发预览共用一次只读查询，不保留查询结果。"""
import asyncio
from collections.abc import Callable

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.database import begin_api_request
from app.models import ArchiveItem
from app.services.archive import MAX_ID, media_rows


def _public_rows(engine: Engine, ids: set[int]) -> dict[int, ArchiveItem]:
    with Session(engine, expire_on_commit=False) as db, db.begin():
        begin_api_request(db, write=False)
        return media_rows(db, ids)


class PreviewBatch:
    def __init__(self, read: Callable[[Engine, set[int]], dict[int, ArchiveItem]] = _public_rows):
        self.read = read
        self.pending: asyncio.Queue[tuple[int, asyncio.Future[ArchiveItem | None]]] = asyncio.Queue(maxsize=64)
        self.worker: asyncio.Task[None] | None = None

    async def get(self, engine: Engine, item_id: int) -> ArchiveItem | None:
        if not 0 < item_id <= MAX_ID:
            return None
        result = asyncio.get_running_loop().create_future()
        async with asyncio.timeout(3):
            await self.pending.put((item_id, result))
        if self.worker is None:
            self.worker = asyncio.create_task(self._drain(engine))
        return await result

    async def _drain(self, engine: Engine) -> None:
        batch = []
        try:
            await asyncio.sleep(0)
            while not self.pending.empty():
                # 取出整批再查，查询期间到达的请求必须看到更新后的图库。
                batch = [self.pending.get_nowait() for _ in range(self.pending.qsize())]
                ids = {i for i, result in batch if not result.cancelled()}
                if not ids:
                    continue
                try:
                    rows = await run_in_threadpool(self.read, engine, ids)
                except Exception as error:
                    for _, result in batch:
                        if not result.cancelled():
                            result.set_exception(error)
                else:
                    for i, result in batch:
                        if not result.cancelled():
                            result.set_result(rows.get(i))
        except asyncio.CancelledError:
            for _, result in batch:
                result.cancel()
            while not self.pending.empty():
                self.pending.get_nowait()[1].cancel()
            raise
        finally:
            self.worker = None
