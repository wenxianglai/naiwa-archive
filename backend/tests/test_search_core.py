"""v1 opt-in search through the public endpoint, on fixture SQLite and PostgreSQL."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, insert
from sqlalchemy.orm import Session

from admin.server import create_app as create_admin
from app.main import create_app
from app.services.vocabulary import split
from app.models import ArchiveItem as Item, MemeTag, Tag
from app.services.labels import set_labels
from tests.auth_helpers import signup
from tests.stores import store
from tests.test_live_api import client


def image(i, *, name=None, likes=0):
    # IDs 1 and 2 straddle midnight on Jan 2 in China.
    added = datetime(2026, 1, 1, 15, 59, tzinfo=timezone.utc) + timedelta(minutes=i-1)
    return dict(sha256=f"{i:064x}", extension="jpg", width=100, height=150,
                file_size=200, name=name, likes=likes, legacy_likes=likes, created_at=added)


class SearchCore(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.root = root
        self.engine = self.enterContext(store(root))
        app = create_app(root, engine=self.engine)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.api = await self.enterAsyncContext(client(app))
        self.model = Mock(return_value=[])
        self.model.suggest.return_value = []
        app.state.finder = self.model
        with Session(self.engine) as db, db.begin():
            for i, (name, tags, series, likes) in enumerate([
                ("大笑", ["经典"], "黑板前", 0),
                (None, ["经典", "大笑"], "课堂", 3),
                ("捧腹大笑", ["艺术"], "世界名画", 10000),
                ("大笑的奶蛙", ["经典", "艺术"], None, 4),
                ("ＥＭＯ", ["神圣"], "神圣奶蛙", 7),
                ("思考", ["神圣"], None, 0),
                ("100%_OK", ["经典"], None, 0),
                ("大笑", ["经典"], "课堂", 10),
                (None, [], "大笑", 0),
            ], 1):
                item = Item(**image(i, name=name, likes=likes))
                if i == 8:
                    item.deleted_at = item.created_at
                set_labels(db, item, tags, series)
                db.add(item)
                db.flush()

    async def page(self, **params):
        res = await self.api.get("memes", params=params)
        assert res.status_code == 200, res.text
        page = res.json()
        assert set(page) == {"data", "liked_ids", "total", "next_cursor"}
        return page

    async def ids(self, q="", **params):
        params.setdefault("mode", "text")
        if q:
            params["q"] = q
        return [row["id"] for row in (await self.page(**params))["data"]]

    async def test_number_variants_and_cross_field_and(self):
        for q in ["１", "#001", "ＮＷ－０００００１", "nw1", "第 1 号", "奶蛙 1", "编号 1"]:
            assert await self.ids(q, mode="hybrid") == [1]
        for q in ["0", "9" * 80, "艺术 1", "NW-8"]:
            assert await self.ids(q) == []
        for q in ("经典 1", "经典 第 1 号", "NW 1，经典"):
            assert await self.ids(q, mode="hybrid") == [1]
        assert await self.ids("经典、大笑  黑板") == [1]
        assert await self.ids("经典，经典   课堂 大笑") == [2]
        assert await self.ids("捧腹 艺术 世界") == [3]
        assert await self.ids("经典 大笑", mode="legacy") == []
        self.model.assert_not_called()

    async def test_number_resolves_merge_in_the_filtered_query(self):
        with Session(self.engine) as db, db.begin():
            source = db.get(Item, 2)
            assert source is not None
            source.merged_into_id = 1

        reads = []

        def record(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("SELECT"):
                reads.append(statement)

        event.listen(self.engine, "after_cursor_execute", record)
        self.addCleanup(event.remove, self.engine, "after_cursor_execute", record)
        for mode in ("legacy", "text"):
            reads.clear()
            assert await self.ids("2", mode=mode) == [1]
            assert len(reads) == 1
            assert await self.ids("2", mode=mode, series="课堂") == []
            assert await self.ids("8", mode=mode) == []
            assert await self.ids("9" * 80, mode=mode) == []
        assert await self.ids("编号 2，黑板", mode="hybrid") == [1]

    async def test_number_with_separators_and_other_terms(self):
        for q in ("奶蛙 2！", "奶蛙 ２。", "编号 2，经典", "经典 编号 2", "经典，奶蛙 NW-2 号"):
            assert await self.ids(q, mode="hybrid") == [2], q
        assert await self.ids("编号 2，艺术") == []
        self.model.assert_not_called()

    async def test_unicode_names_match_themselves(self):
        names = ("Straße", "ΟΣ", "ÉCOLE")
        with Session(self.engine) as db, db.begin():
            db.add_all([Item(**image(i, name=name)) for i, name in enumerate(names, 10)])
        for i, name in enumerate(names, 10):
            assert await self.ids(name) == [i], name
        assert await self.ids("EmO ＥＭＯ 神圣") == [5]

    async def test_normalization_fallback_and_literals(self):
        assert await self.ids("EmO") == [5]
        assert await self.ids("神圣奶蛙") == [5]
        assert await self.ids("神圣图片") == [5, 6]
        assert await self.ids("奶蛙大笑表情包") == await self.ids("大笑")
        assert await self.ids("奶蛙") == [4, 5]
        for q in ["%", "_", "100％＿ok"]:
            assert await self.ids(q) == [7]
        for q in ["，，", "表情包", "奶龙", "经典 未知词"]:
            assert await self.ids(q) == []

    async def test_generic_fallback_ignores_punctuation_fragments(self):
        assert await self.ids("【奶蛙】大笑") == [1, 2, 9, 4, 3]
        assert await self.ids("大笑（表情包）") == [1, 2, 9, 4, 3]
        assert await self.ids("【表情包】") == []

    async def suggestions(self, q: str) -> list[str]:
        res = await self.api.get("suggestions", params={"q": q})
        assert res.status_code == 200, res.text
        assert set(res.json()) == {"data"}
        return res.json()["data"]

    async def test_compact_titles_and_legacy_contract(self):
        title = "不发奶龙，从我做起"
        with Session(self.engine) as db, db.begin():
            item = Item(**image(10, name=title))
            set_labels(db, item, ["奶 蛙—娘"], "切换：愤怒模式！")
            db.add(item)
            db.add(Item(**image(11, name="IN the Aeroplane")))
        for text in (title, "不发奶龙从我做起", "奶龙，从我", "奶 龙！从 我", "不发奶龙-从我做起",
                     "奶蛙娘", "切换愤怒模式", "奶蛙娘 愤怒模式"):
            assert await self.ids(text) == [10], text
        for text in ("intheaero", "ＩＮ　ＴＨＥ", "in_the", "in _ the", "in-the", "in.the", "in\tthe"):
            assert await self.ids(text) == [11], text
        assert await self.ids("奶龙从我", mode="legacy") == []
        assert await self.ids("奶龙从我", mode="legacy", sort="relevance") == [10]
        assert await self.ids("奶龙从我", tag=["奶蛙娘"]) == []  # Explicit filters remain exact.
        assert await self.ids("奶龙从我", tag=["奶 蛙—娘"]) == [10]
        assert (await self.page(mode="text", q="奶龙从我"))["data"][0]["name"] == title

    async def test_compact_is_per_field_and_preserves_literals(self):
        with Session(self.engine) as db, db.begin():
            db.add(Item(**image(10, name="C++ × 🐸")))
            db.add(Item(**image(11, name="C 🐸")))
        assert await self.ids("典大") == []  # Cannot bridge the tags 经典 and 大笑.
        assert await self.ids("经典 大笑") == [1, 2, 4]
        assert await self.ids("C++") == [10]
        assert await self.ids("×🐸") == [10]
        assert await self.ids("🐸", sort="oldest") == [10, 11]
        assert await self.ids("100OK") == []  # % remains significant.
        assert await self.ids("100%OK") == [7]
        assert await self.ids("＃２，经典") == [2]
        self.model.return_value = [f"{1:064x}"]
        for text in ("，，", "——", "【】", "...", "！？，"):
            assert await self.ids(text, mode="hybrid") == []
        self.model.assert_not_called()

    async def test_compact_ranking_pagination_and_hybrid(self):
        with Session(self.engine) as db, db.begin():
            for i, title in enumerate(["你好，世界", "你好世界", "你好呀世界", "说你好世界"], 10):
                db.add(Item(**image(i, name=title, likes=i)))
        assert await self.ids("你好，世界") == [10, 11, 13, 12]
        assert await self.ids("你好世界") == [11, 10, 13]
        assert await self.ids("你好 世界", sort="likes") == [13, 12, 11, 10]
        self.model.return_value = [f"{i:064x}" for i in (13, 10, 1)]
        query = dict(q="你好，世界", mode="hybrid", limit=2)
        first = await self.page(**query)
        self.model.assert_called_with("你好，世界")
        assert first["total"] == 5 and [m["id"] for m in first["data"]] == [10, 11]
        assert await self.ids(**query, cursor=first["next_cursor"]) == [13, 12]
        assert await self.ids("你好，世界", mode="hybrid", tag="经典") == [1]

    async def test_contiguous_matches_rank_by_score_despite_earlier_occurrences(self):
        with Session(self.engine) as db, db.begin():
            db.add(Item(**image(10, name="世界你好世界", likes=1000)))
            db.add(Item(**image(11, name="说你好世界")))
        first = await self.page(mode="text", q="你好 世界", limit=1)
        assert [row["id"] for row in first["data"]] == [10]
        assert await self.ids("你好 世界", cursor=first["next_cursor"]) == [11]

    async def test_suggestions_count_distinct_pictures_across_spellings(self):
        with Session(self.engine) as db, db.begin():
            db.add(Item(**image(10, name="你好，世界", likes=5)))
            db.add(Item(**image(11, name="你好世界")))
            friend = Item(**image(12, name="你好朋友", likes=100))
            set_labels(db, friend, ["你好 朋友"], "你好朋友")
            db.add(friend)
        suggestions = await self.suggestions("你好")
        assert suggestions[0] == "你好，世界"
        assert len(suggestions) == 2

    async def test_title_suggestions_preserve_display_and_deduplicate(self):
        with Session(self.engine) as db, db.begin():
            for i, title in enumerate(["你好，世界", "你 好世界", "你好故事", "小你好故事", "intheaeroplane"], 10):
                item = Item(**image(i, name=title, likes=20 if i == 10 else 0))
                if i == 12:
                    set_labels(db, item, ["你好故事"], "你好故事")
                db.add(item)
        assert await self.suggestions("捧腹") == ["捧腹大笑"]
        assert await self.suggestions("in the") == ["intheaeroplane"]
        assert await self.suggestions("ＩＮ－ＴＨＥ") == ["intheaeroplane"]
        expected = ["你好，世界", "你好故事", "小你好故事"]
        for typed in ("你好，", "你 好", "你－好"):
            assert await self.suggestions(typed) == expected
        for word in expected:
            assert await self.ids(word)
        self.model.suggest.return_value = [("你好世界", [f"{10:064x}"]), ("你好坏", [f"{8:064x}"])]
        assert await self.suggestions("你好，") == expected
        self.model.suggest.assert_called_with("你好，")

    async def test_suggestions_visibility_order_and_limit(self):
        with Session(self.engine) as db, db.begin():
            for i in range(10, 24):
                item = Item(**image(i, name=f"测试图{i}", likes=i))
                if i == 23:
                    item.deleted_at = item.created_at
                if i == 22:
                    item.merged_into_id = 1
                db.add(item)
            db.add(Item(**image(24, name="测试图10")))
        for text in ("＃１２", "第 12 号", "NW-000001", "１２", "，！", "—", "_"):
            assert await self.suggestions(text) == []
        self.model.suggest.assert_not_called()
        assert await self.suggestions("测 试") == ["测试图10", *[f"测试图{i}" for i in range(21, 14, -1)]]

    async def test_ranking_sort_and_no_duplicate_tag_boost(self):
        assert await self.ids("大笑") == [1, 2, 9, 4, 3]
        assert await self.ids("大笑", mode="legacy", sort="relevance") == [1, 2, 9, 4, 3]
        assert await self.ids("大笑", sort="likes") == [3, 4, 2, 9, 1]
        assert await self.ids("大笑", sort="newest") == [9, 4, 3, 2, 1]
        assert await self.ids("大笑", sort="oldest") == [1, 2, 3, 4, 9]
        assert await self.ids() == [9, 7, 6, 5, 4, 3, 2, 1]

    async def test_model_breaks_only_ties_across_pages(self):
        with Session(self.engine) as db, db.begin():
            second = db.get(Item, 2)
            assert second is not None
            second.likes = 5
            other = Item(**image(10, likes=5))
            set_labels(db, other, ["经典", "大笑"], None)
            db.add(other)
        # 1 号得 97.5 分，2 号和 10 号同为 97 分。模型只能改变后两张的顺序。
        assert await self.ids("经典 大笑") == [1, 10, 2, 4]
        self.model.return_value = [f"{2:064x}"]
        query = dict(mode="hybrid", q="经典 大笑", limit=2)
        first = await self.page(**query)
        assert [row["id"] for row in first["data"]] == [1, 2]
        assert await self.ids(**query, cursor=first["next_cursor"]) == [10, 4]

    async def test_ranges_and_tags(self):
        assert await self.ids(tag=["艺术", "经典"]) == [4]
        assert await self.ids(tag=["艺术", "经典"], tag_mode="any", exclude_tag="大笑") == [7, 4, 3, 1]
        assert await self.ids(exclude_tag=["艺术", "神圣"], min_likes=3, max_likes=3) == [2]
        assert await self.ids(mode="legacy", max_likes=0, tag="经典") == [7, 1]
        assert await self.ids(added_after="2026-01-01", added_before="2026-01-01") == [1]
        assert (await self.ids(added_after="2026-01-02", sort="oldest"))[0] == 2
        assert await self.ids(added_before="2025-12-31") == []

    async def test_hybrid_filters_and_legacy_prefix(self):
        self.model.return_value = [f"{i:064x}" for i in (8, 3, 2, 2, 1, 99)]
        assert await self.ids("无", mode="legacy", ask="笑", tag="神圣") == [3, 2, 1]
        assert await self.ids("无", mode="hybrid", tag="经典", series="课堂") == [2]
        self.model.assert_called_with("无")
        assert await self.ids("无", mode="hybrid", exclude_tag="艺术", min_likes=1) == [2]
        assert await self.ids("无", mode="hybrid", added_before="2026-01-01") == [1]
        assert await self.ids("无", mode="legacy", ask="笑", max_likes=0) == [1]
        assert await self.ids("无", mode="hybrid", tag=["大笑", "艺术"], tag_mode="any") == [3, 2]
        assert await self.ids("无", mode="hybrid", tag=["大笑", "艺术"]) == []
        assert await self.ids("思考", mode="hybrid", sort="relevance") == [6, 3, 2, 1]
        assert await self.ids("大笑", mode="hybrid", ask="笑", sort="oldest") == [1, 2, 3, 4, 9]
        self.model.assert_called_with("笑")
        assert await self.ids(mode="hybrid", ask="没有文字匹配") == [3, 2, 1]
        self.model.reset_mock()
        assert await self.ids("无", ask="笑") == []
        self.model.assert_not_called()
        self.model.return_value = []
        assert await self.ids("大笑", mode="hybrid") == await self.ids("大笑")

    async def test_cursor_isolation_and_liked_ids(self):
        await signup(self.api)
        assert (await self.api.put("memes/2/like")).status_code == 200
        self.model.return_value = [f"{6:064x}", f"{5:064x}"]
        query = dict(mode="hybrid", q="大笑", exclude_tag=["神圣", "艺术"], added_after="2026-01-01")
        first = await self.page(**query, limit=1)
        assert first["total"] == 3
        cursor = first["next_cursor"]
        second = await self.page(**{**query, "exclude_tag": ["艺术", "神圣", "神圣"]}, cursor=cursor)
        assert second["liked_ids"] == [2] and second["total"] == 3
        changes: list[dict] = [
            dict(mode="text"), dict(sort="likes"), dict(exclude_tag="艺术"),
            dict(added_before="2026-01-03"), dict(min_likes=0), dict(tag_mode="any"),
        ]
        for changed in changes:
            response = await self.api.get("memes", params={**query, **changed, "cursor": cursor})
            assert response.status_code == 422 and response.json()["error"]["code"] == "INVALID_CURSOR"
        self.model.return_value = []
        response = await self.api.get("memes", params={**query, "cursor": cursor})
        assert response.json()["error"]["code"] == "INVALID_CURSOR"

    async def test_invalid_queries(self):
        for params in [dict(mode="bad"), dict(tag_mode="or"), dict(min_likes=-1), dict(max_likes=2**40),
                       dict(min_likes=5, max_likes=4), dict(added_before="2026-02-30"), dict(added_after="1710000000"),
                       dict(added_after="2025-02-10", added_before="2025-02-09"),
                       dict(exclude_tag=["t"] * 11), dict(exclude_tag=" "), dict(q="\0")]:
            res = await self.api.get("memes", params=params)
            assert res.status_code == 422, params
            assert res.json()["error"]["code"] == "INVALID_ARGUMENT"

    async def test_thousand_tied_results(self):
        with Session(self.engine) as db, db.begin():
            db.execute(insert(Item), [image(i, name="千张测试") for i in range(10, 1010)])
            tag = Tag(name="批量")
            db.add(tag)
            db.flush()
            db.execute(insert(MemeTag), [dict(meme_id=i, tag_id=tag.id, position=0) for i in range(10, 1010)])
        cursor = None
        seen: list[int] = []
        while True:
            page = await self.page(mode="text", q="千张 批量", limit=50, **({"cursor": cursor} if cursor else {}))
            assert page["total"] == 1000
            seen.extend(row["id"] for row in page["data"])
            cursor = page["next_cursor"]
            if not cursor:
                break
            assert len(seen) < 1000
        assert seen == list(range(1009, 9, -1))

    async def test_vocabulary_only_after_filtered_miss(self):
        expected = [1, 2, 4]
        for q in ("经典大笑", "大笑经典", "经典大笑奶蛙", "经典-大笑"):
            assert await self.ids(q) == expected
        assert await self.ids("艺术世界名画") == [3]
        assert await self.ids("大笑经典 2") == [2]
        assert await self.ids("经典大笑", sort="likes") == [4, 2, 1]
        assert await self.ids("经典大笑", mode="legacy") == []
        assert await self.ids("经典未知词") == []
        assert await self.ids("大笑大笑") == []
        assert await self.ids("经典大笑", exclude_tag="经典") == []
        page = await self.page(q="经典大笑", mode="text", limit=1)
        assert page["total"] == 3
        assert await self.ids("经典大笑", cursor=page["next_cursor"]) == [2, 4]
        with Session(self.engine) as db, db.begin():
            item = Item(**image(10, name="经典大笑"))
            set_labels(db, item, ["经典大笑"], None)
            db.add(item)
        assert await self.ids("经典大笑") == [10]
        assert await self.ids("经典大笑", tag="经典") == expected
        response = await self.api.get("memes", params=dict(q="经典大笑", mode="text", cursor=page["next_cursor"]))
        assert response.status_code == 422

    async def test_vocabulary_follows_visible_labels(self):
        with Session(self.engine) as db, db.begin():
            item = Item(**image(10, name="舞蹈"))
            set_labels(db, item, ["经典"], None)
            db.add(item)
            hidden = Item(**image(11))
            set_labels(db, hidden, ["舞蹈"], None)
            hidden.deleted_at = hidden.created_at
            db.add(hidden)
        assert await self.ids("经典舞蹈") == []
        with Session(self.engine) as db, db.begin():
            db.get_one(Item, 11).deleted_at = None
        assert await self.ids("经典舞蹈") == [10]

    async def test_maximum_length_query(self):
        # Forty separate terms, or up to forty two-character vocabulary segments.
        chars = "".join(chr(0x4e00 + i) for i in range(40))
        with Session(self.engine) as db, db.begin():
            db.add(Item(**image(10, name=chars)))
        assert await self.ids(" ".join(chars)) == [10]
        assert await self.ids("经典" * 40) == []

    async def test_proximity_sort_and_model(self):
        with Session(self.engine) as db, db.begin():
            db.add(Item(**image(10, name="愤怒的模式")))
            db.add(Item(**image(11, name="愤怒的其他模式", likes=10000)))
            db.add(Item(**image(12, name="模式很愤怒")))
            db.add(Item(**image(13, name="愤怒模式")))
        self.model.return_value = [f"{i:064x}" for i in (1, 11)]
        q = "愤怒 模式"
        first = await self.page(q=q, mode="hybrid", limit=2)
        assert [item["id"] for item in first["data"]] == [13, 10]
        assert await self.ids(q, mode="hybrid", cursor=first["next_cursor"]) == [11, 12, 1]
        assert await self.ids(q, sort="likes") == [11, 13, 12, 10]

    async def test_debug_requires_local_admin_and_matches_public(self):
        app = create_admin(self.root, engine=self.engine, search_diagnostics=True)
        admin = await self.enterAsyncContext(AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost"))
        path = "/checks/search"
        query = dict(q="经典大笑", limit=2)
        assert (await self.api.post("checks/search", json=query)).status_code == 404
        assert (await admin.post(path, json=query)).status_code == 403
        admin.headers["X-Naiwa-Admin"] = "1"
        assert (await admin.post(path, json=query, headers={"Origin": "https://example.com"})).status_code == 403
        for bad in ({}, dict(q="经典", mode="legacy"), dict(q="大笑", cursor="bad")):
            assert (await admin.post(path, json=bad)).status_code == 422
        with patch("admin.search_debug.configured_finder") as configured:
            data = (await admin.post(path, json=query)).json()
            page = await self.page(**query, mode="text")
            assert data["strategy"] == "vocabulary" and data["tokens"] == ["经典", "大笑"]
            assert data["total"] == page["total"] and data["next_cursor"] == page["next_cursor"]
            assert [m["id"] for m in data["data"]] == [m["id"] for m in page["data"]]
            first = data["data"][0]
            assert {h["field"] for h in first["matches"]} == {"name", "tag"}
            assert first["score"] == 97.5 and first["likes_bonus"] == 0
            assert (await admin.post(path, json=dict(q="#1", mode="hybrid"))).json()["strategy"] == "id"
            configured.assert_not_called()
            configured.return_value = self.model
            self.model.return_value = [f"{i:064x}" for i in (8, 3, 1)]
            data = (await admin.post(path, json=dict(q="经典大笑", mode="hybrid"))).json()
            assert data["model"] == dict(source="http", candidates=3, visible=2)
            assert [row["id"] for row in data["data"]] == await self.ids("经典大笑", mode="hybrid")
            assert data["data"][-1]["score"] == 60
            assert data["data"][-1]["model_rank"] == 1
            assert "sha256" not in str(data)


def test_segmentation_prefers_shortest_complete_path_then_longest_left():
    names = {"甲乙", "丙丁", "戊己", "甲乙丙", "丁戊己", "甲乙丙丁"}
    assert split("甲乙丙丁戊己", names) == ("甲乙丙丁", "戊己")
    assert split("甲乙丙丁戊庚", names) == ("甲乙丙丁戊庚",)
    assert split("甲乙丙丁戊己", names - {"甲乙丙丁"}) == ("甲乙丙", "丁戊己")
