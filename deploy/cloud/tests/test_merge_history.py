from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release import ship


def pull(number, merged="2026-01-02T03:04:05Z", base="main"):
    return dict(number=number, title="首页\n$(echo hello)", base={"ref": base}, merged_at=merged,
                updated_at="2026-01-04T00:00:00Z", merge_commit_sha="a" * 40)


def card(number, status="SUCCESS"):
    return dict(id="current", status=status, meta={"cliMessage": f"PR #{number} 已有标题"})


class MergeHistory(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.history = dict(since="2026-01-02T03:04:05Z", seen=[1])
        self.cards = [card(4), card(3, "REMOVED")]
        self.pages = [[pull(5), pull(2), pull(2), pull(3), pull(4), pull(1),
                       pull(6, None), pull(7, base="other"), pull(8, "2026-01-01T00:00:00Z")]]
        self.uploads = []
        stack.enter_context(patch.dict(ship.os.environ, {
            "RAILWAY_SERVICE_ID": "release-id", "RAILWAY_DEPLOYMENT_ID": "current",
            "RAILWAY_SERVICE_NAME": "release", "RAILWAY_PROJECT_ID": "project", "RAILWAY_ENVIRONMENT_ID": "prod",
        }))
        for name, value in (("GH", "owner/repo"), ("PROJECT", "project"), ("ENV", "prod")):
            stack.enter_context(patch.object(ship, name, value, create=True))
        stack.enter_context(patch.object(ship, "railway", side_effect=self.railway))
        self.lookup = stack.enter_context(patch.object(ship.urllib.request, "urlopen", side_effect=self.github))

    def github(self, req, timeout):
        self.assertIn("/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page=", req.full_url)
        page = int(req.full_url.split("=")[-1])
        return BytesIO(json.dumps(self.pages[page - 1]).encode())

    def railway(self, svc, *args, **kwargs):
        self.assertEqual(svc, "release-id")
        if args == ("variable", "list"):
            return json.dumps(dict(DEPLOY_STATE=json.dumps({"sha": "b" * 40}), MERGE_HISTORY=json.dumps(self.history)))
        if args[:2] == ("variable", "set"):
            self.assertTrue(args[2].startswith("MERGE_HISTORY="))
            self.assertEqual(args[3:], ("--skip-deploys",))
            self.history = json.loads(args[2].split("=", 1)[1])
        elif args[0] == "up":
            self.assertEqual(args[1:-1], ("/opt/release-source", "--path-as-root", "--no-gitignore",
                                         "--detach", "--message"))
            self.uploads.append(args[-1])
        else:
            self.assertEqual(args, ("deployment", "list", "--limit", "100"))
            return json.dumps(self.cards)
        return "{}"

    def sync(self):
        ship.sync_merge_history(json.dumps(self.history))

    def test_batch_and_reentry(self):
        self.pages = [[pull(9, None)] * 99 + [pull(5)], self.pages[0]]
        self.sync()
        self.assertEqual(self.uploads, ["PR #2 首页 $(echo hello) · 已合并 2026-01-02T03:04:05Z · aaaaaaaaaaaa"])
        self.assertEqual(self.history["seen"], [1, 3, 4])
        self.cards.insert(0, card(2, "BUILDING"))
        self.sync()
        self.assertEqual(len(self.uploads), 1)
        self.cards[0] = card(2)
        self.sync()
        self.assertTrue(self.uploads[1].startswith("PR #5 "))
        self.cards.insert(0, card(5))
        self.sync()
        self.assertEqual(self.history, dict(since="2026-01-02T03:04:05Z", seen=[1, 2, 3, 4, 5]))
        self.cards = [card(5)]
        self.sync()
        self.assertEqual(len(self.uploads), 2)

    def test_missing_metadata_cannot_loop(self):
        self.cards = [dict(id="current", status="SUCCESS", meta=None)]
        for _ in range(5):
            self.sync()
        self.assertEqual(len(self.uploads), 2)
        self.assertEqual(self.history["seen"], [1])

    def test_unlabeled_replacement_waits_for_review(self):
        self.sync()
        self.cards.insert(0, dict(id="next", status="SUCCESS", meta=None))
        with patch.dict(ship.os.environ, RAILWAY_DEPLOYMENT_ID="next"):
            self.sync()
        self.assertEqual(len(self.uploads), 1)
        self.assertNotIn(2, self.history["seen"])

    def test_failed_build_can_retry_from_active_service(self):
        self.sync()
        self.cards.insert(0, dict(card(2, "FAILED"), id="failed"))
        self.sync()
        self.assertEqual(len(self.uploads), 2)
        self.assertEqual(self.uploads[0], self.uploads[1])
        self.assertNotIn(2, self.history["seen"])

    def test_busy_or_failed_or_replaced(self):
        for blocked in (card(4, "FAILED"), card(4, "QUEUED"), card(4, "DEPLOYING"), dict(card(4), id="replacement")):
            self.cards = [blocked]
            self.sync()
        self.assertFalse(self.uploads)

    def test_cursor_keeps_overlap_only_after_catchup(self):
        self.pages = [[pull(n, "2026-01-03T00:00:00Z") for n in range(1, 101)], []]
        self.history["seen"] = list(range(1, 100))
        self.sync()
        self.assertEqual(self.history["since"], "2026-01-02T03:04:05Z")
        self.cards = [card(100)]
        self.sync()
        self.assertEqual(self.history["since"], "2026-01-03T00:00:00Z")
        self.assertEqual(len(self.uploads), 1)

    def test_unchanged_and_pending_ci_still_record_merges(self):
        for head, number in (("b" * 40, 2), ("c" * 40, 5)):
            with patch.object(ship, "head", return_value=head), patch.object(ship, "ci", return_value=False), \
                    patch.object(ship.time, "sleep", side_effect=StopIteration):
                with self.assertRaises(StopIteration):
                    ship.main()
            self.assertTrue(self.uploads[-1].startswith(f"PR #{number} "))
            self.cards.insert(0, card(number))
        self.assertEqual(len(self.uploads), 2)

    def test_history_runs_after_production_attempt_and_survives_failures(self):
        self.lookup.side_effect = TimeoutError
        with patch.object(ship, "update", side_effect=[RuntimeError("held"), None]) as update, \
                patch.object(ship.time, "sleep", side_effect=[None, StopIteration]):
            with self.assertRaises(StopIteration):
                ship.main()
        self.assertEqual(update.call_count, 2)
        self.assertEqual(self.lookup.call_count, 2)
        self.assertFalse(self.uploads)


if __name__ == "__main__":
    unittest.main()
