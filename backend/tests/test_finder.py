import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from time import sleep
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.mock import create_fixture_app
from app.models import ArchiveItem
from app.services.finder import MOST, SPARE, Finder


@contextmanager
def model(answer, *, status=200, wait=0.0):
    """A stand-in for the search model. Yields its address and what it was asked."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            asked.append((url.path, parse_qs(url.query)))
            sleep(wait)
            body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            try:
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass  # The API has stopped waiting.

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", asked
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


class TestFinder(TestCase):
    def test_hashes_in_order(self):
        a, b = "a" * 64, "b" * 64
        rows = [{"sha256": b}, {"name": "no file"}, {"sha256": a}, {"sha256": b}, {"sha256": "A"}, {"sha256": 3}]
        with model({"data": rows}) as (url, asked):
            assert Finder(url + "/")("不想上班 & 100%") == [b, a]
        assert asked == [("/search", {"q": ["不想上班 & 100%"], "n": [str(MOST)]})]

    def test_not_asked(self):
        with patch("app.services.finder.opener.open") as opened:
            assert Finder("")("圣诞") == []
            for text in (None, "15", "001"):
                assert Finder("http://127.0.0.1:1")(text) == []
        opened.assert_not_called()

    def test_failures_find_nothing_and_keep_words_private(self):
        for answer in (b"", b"<html>", b"[]", b"null", {"data": None}, {"data": [1]}, {"error": "x"}):
            with model(answer) as (url, _), self.assertLogs("uvicorn.error", "WARNING") as logs:
                assert Finder(url)("我的秘密") == [], answer
            assert "我的秘密" not in "".join(logs.output) and "%E6" not in "".join(logs.output)
        with model({"data": []}, status=500) as (url, _), self.assertLogs("uvicorn.error"):
            assert Finder(url)("圣诞") == []
        with self.assertLogs("uvicorn.error"):  # The server above has stopped.
            assert Finder(url)("圣诞") == []

    def test_suggest(self):
        a = "a" * 64
        rows = [{"text": "好累", "sha256": [a, a, "x"]}, {"text": "好困", "sha256": []}, {"text": 3, "sha256": [a]}, {"text": "好"}]
        with model({"data": rows}) as (url, asked):
            assert Finder(url).suggest("hao lei") == [("好累", [a]), ("好困", [])]
        assert asked == [("/suggest", {"q": ["hao lei"], "n": [str(SPARE)]})]
        assert Finder("").suggest("好") == [] == Finder("http://127.0.0.1:1").suggest("15")
        with model({"data": [1]}) as (url, _), self.assertLogs("uvicorn.error"):
            assert Finder(url).suggest("好") == []

    def test_slow_model(self):
        with patch("app.services.finder.TIMEOUT", 0.05), model({"data": []}, wait=0.3) as (url, _):
            with self.assertLogs("uvicorn.error"):
                assert Finder(url)("圣诞") == []

    def test_address(self):
        for url in ("127.0.0.1:8770", "file:///etc/passwd", "http://"):
            with self.assertRaises(ValueError):
                Finder(url)


class TestAsk(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = create_fixture_app()
        await self.enterAsyncContext(self.app.router.lifespan_context(self.app))
        self.api = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=self.app), base_url="http://localhost/api/v1/"))

    def finds(self, *ids):
        """Let the model find these pictures, and one that the archive does not have."""
        with Session(self.app.state.engine) as db:
            hashes = {i: h for i, h in db.execute(select(ArchiveItem.id, ArchiveItem.sha256))}
        self.app.state.finder = lambda text: ["f" * 64, *(hashes[i] for i in ids)] if text else []

    async def ids(self, **query):
        response = await self.api.get("memes", params=query)
        assert response.status_code == 200, response.text
        body = response.json()
        return [row["id"] for row in body["data"]], body["total"]

    async def test_found_first_then_labels(self):
        self.finds(3, 17, 8)
        assert await self.ids(ask="在教室里发呆", q="黑板") == ([3, 17, 8, 22, 5, 1], 6)
        assert await self.ids(ask="黑板") == ([3, 17, 8, 22, 5, 1], 6)
        assert await self.ids(ask="艺术 经典", tag=["艺术", "经典"]) == ([3, 17, 8, 9, 4], 5)
        assert await self.ids(ask="没有这个标签") == ([3, 17, 8], 3)
        assert await self.ids(q="黑板") == ([22, 17, 5, 1], 4)  # As before.

    async def test_without_model(self):
        for query in ({"q": "黑板"}, {"tag": "艺术"}, {"series": "画廊", "sort": "likes"}):
            assert await self.ids(**query, ask="随便写的") == await self.ids(**query)
        assert await self.ids(ask="黑板") == await self.ids(q="黑板")
        assert await self.ids(ask="不想上班") == ([], 0)

    async def test_deleted_pictures_stay_hidden(self):
        self.finds(3, 17)
        with Session(self.app.state.engine) as db, db.begin():
            picture = db.get(ArchiveItem, 3)
            assert picture is not None
            picture.deleted_at = picture.created_at
        assert await self.ids(ask="在教室里发呆") == ([17], 1)

    async def test_ranked_pages_preserve_fallback_order(self):
        self.finds(3, 17, 8, 17)
        for sort in ("oldest", "likes", "newest"):
            ordinary, _ = await self.ids(q="黑板", sort=sort)
            expected = [3, 17, 8, *(i for i in ordinary if i not in {3, 17, 8})]
            params: dict[str, str | int] = {"ask": "黑板", "sort": sort, "limit": 1}
            for index, item_id in enumerate(expected):
                page = (await self.api.get("memes", params=params)).json()
                assert page["total"] == len(expected)
                assert [item["id"] for item in page["data"]] == [item_id]
                assert bool(page["next_cursor"]) == (index + 1 < len(expected))
                params["cursor"] = page["next_cursor"]

    async def test_pages(self):
        self.finds(3, 17, 8)
        seen, cursor = [], None
        while True:
            page = (await self.api.get("memes", params={
                "ask": "黑板", "limit": 2, **({"cursor": cursor} if cursor else {})})).json()
            seen += [row["id"] for row in page["data"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
            last = cursor
        assert seen == [3, 17, 8, 22, 5, 1]
        for other in ({"ask": "圣诞"}, {"q": "黑板"}):
            response = await self.api.get("memes", params={**other, "cursor": last})
            assert response.json()["error"]["code"] == "INVALID_CURSOR"
        # The model stops between two pages, and the last picture was one that only it had found.
        first = (await self.api.get("memes", params={"ask": "黑板", "limit": 1})).json()
        self.app.state.finder = lambda text: []
        response = await self.api.get("memes", params={"ask": "黑板", "cursor": first["next_cursor"]})
        assert response.json()["error"]["code"] == "INVALID_CURSOR"

    async def test_cursor_rejects_changed_prefix_even_if_last_id_survives(self):
        self.finds(3, 17, 8)
        query: dict[str, str | int] = {"ask": "黑板", "limit": 2}
        first = (await self.api.get("memes", params=query)).json()
        assert [row["id"] for row in first["data"]] == [3, 17]
        for order in ((), (8, 17, 3)):
            self.finds(*order)
            response = await self.api.get("memes", params={**query, "cursor": first["next_cursor"]})
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "INVALID_CURSOR"

    async def test_searchable_suggestions(self):
        with Session(self.app.state.engine) as db, db.begin():
            item = db.get(ArchiveItem, 3)
            assert item is not None
            item.labels[0].label.name = "CAFÉ"
            likely = [(text, [item.sha256]) for text in (" ", "字" * 81, "123456", " CAFÉ ")]
        assert await self.suggested("ca") == ["CAFÉ"]
        with patch.object(self.app.state.finder, "suggest", return_value=likely):
            assert await self.suggested("ca") == ["CAFÉ"]
        for word in ("CAFÉ", "café"):
            assert 3 in (await self.ids(ask=word))[0]

    async def test_suggestion_and_search_use_the_same_unicode_rules(self):
        with Session(self.app.state.engine) as db, db.begin():
            item = db.get(ArchiveItem, 3)
            assert item is not None
            item.labels[0].label.name = "ΟΣΑ_%"
            likely = [(text, [item.sha256]) for text in ("\ud800", "a\x00b")]
        with patch.object(self.app.state.finder, "suggest", return_value=likely):
            assert await self.suggested("ΟΣ") == ["ΟΣΑ_%"]
        for word in ("ΟΣ", "οσα_%", "ΟΣΑ_%"):
            assert 3 in (await self.ids(ask=word))[0]
        assert 3 not in (await self.ids(ask="ΟΣΑ%%"))[0]

    async def suggested(self, q):
        response = await self.api.get("suggestions", params={"q": q})
        assert response.status_code == 200, response.text
        return response.json()["data"]

    async def test_suggestions(self):
        assert await self.suggested("艺") == ["艺术"]  # Without a model: tags and series.
        assert await self.suggested("艺术") == await self.suggested("3") == []
        with Session(self.app.state.engine) as db, db.begin():
            shown, gone = db.get(ArchiveItem, 3), db.get(ArchiveItem, 17)
            assert shown is not None and gone is not None
            gone.deleted_at = gone.created_at
            likely = [("艺高胆大", [shown.sha256]), ("艺考", [gone.sha256]), ("艺人", ["f" * 64]), ("艺术", [shown.sha256])]
        with patch.object(self.app.state.finder, "suggest", return_value=likely):
            assert await self.suggested(" 艺 ") == ["艺高胆大", "艺术"]
        for q in (None, " ", "字" * 81):
            assert (await self.api.get("suggestions", params={"q": q} if q else {})).status_code == 422

    async def test_invalid(self):
        for ask in ("", "  ", "字" * 81):
            assert (await self.api.get("memes", params={"ask": ask})).status_code == 422
