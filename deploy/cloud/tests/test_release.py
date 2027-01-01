from contextlib import ExitStack
from io import BytesIO
import json
from unittest.mock import patch, Mock
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pack
import prepare
from release import ship
import unittest


class ReleaseGuard(unittest.TestCase):
    def test_release_revision_is_exact_and_not_replaced(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "deploy").mkdir()
            with self.assertRaises(ValueError):
                ship.stamp_admin(root, "a" * 12)
            ship.stamp_admin(root, "a" * 40)
            marker = root / "deploy/release-commit.txt"
            try:
                self.assertEqual(marker.read_bytes(), b"a" * 40 + b"\n")
                self.assertFalse(marker.stat().st_mode & 0o222)
                with self.assertRaises(FileExistsError):
                    ship.stamp_admin(root, "b" * 40)
            finally:
                marker.chmod(0o600)

    def test_database_script_change_requires_review(self):
        sha = "b" * 40

        def run(cwd, *args):
            if args[:2] == ("git", "rev-parse"):
                return sha
            if args[:2] == ("git", "diff") and "deploy" in args:
                return "deploy/database/02_operations.sql"
            if args[:2] == ("git", "checkout"):
                self.fail("未经复核不能开始构建")
            return ""

        with tempfile.TemporaryDirectory() as root, patch.object(ship, "run", run), \
                patch.object(ship, "REMOTE", "unused", create=True), \
                patch.object(ship, "ANCHOR", "a" * 40, create=True), \
                patch.object(ship.os, "chown", create=True):
            with self.assertRaisesRegex(ship.ReviewRequired, "needs review"):
                ship.build(Path(root), sha, "a" * 40)


class Release(unittest.TestCase):
    stack_healthy = staticmethod(ship.healthy)
    deploy_service = staticmethod(ship.service)

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.state = {"sha": "0" * 40}
        self.new = "a" * 40
        stack.enter_context(patch.object(ship, "GH", "owner/repo", create=True))
        self.lookup = stack.enter_context(patch.object(ship.urllib.request, "urlopen"))
        self.lookup.side_effect = lambda *args, **kwargs: BytesIO(b"[]")
        self.git = stack.enter_context(patch.object(ship, "run", return_value="Update gallery"))
        for name in ("head", "ci", "build", "remember", "service", "rows", "worker", "healthy"):
            stack.enter_context(patch.object(ship, name))
        ship.head.return_value = self.new
        ship.ci.return_value = True
        ship.build.return_value = dict(api="api-v2", publisher="publisher-v2", admin="admin-v2")
        ship.service.side_effect = lambda n, *_: n
        ship.worker.return_value = "version"
        ship.rows.side_effect = lambda n: [{"id": n, "status": "SUCCESS"}]

    def test_railway_messages_use_merged_pr(self):
        pr = dict(
            number=126, title="更新图库\n\x00$(echo hello)", base={"ref": "main"},
            merged_at="2026-12-30T17:54:40Z", merge_commit_sha=self.new,
        )
        self.lookup.side_effect = [BytesIO(json.dumps([
            dict(pr, number=1, merged_at=None), dict(pr, number=2, base={"ref": "other"}),
            dict(pr, number=3, merge_commit_sha=self.state["sha"]), pr,
        ]).encode())]
        deployment = "01234567-89ab-cdef-0123-456789abcdef"
        ship.service.side_effect = self.deploy_service
        ship.rows.side_effect = [[], [{"id": deployment, "status": "SUCCESS"}]] * 3
        with patch.object(ship, "railway", return_value=deployment) as cli, patch.object(ship.time, "sleep"):
            ship.update(self.state)
        self.assertEqual([call.args[-1] for call in cli.call_args_list], [
            f"PR #126 更新图库 $(echo hello) · {service} · aaaaaaaaaaaa"
            for service in ("api", "publisher", "admin")
        ])
        self.lookup.assert_called_once()

    def test_website_only_logs_pr(self):
        ship.build.return_value = {}
        self.lookup.side_effect = TimeoutError
        self.git.return_value = "Merge pull request #23 from owner/site\n\n图库样式"
        with patch.object(ship, "out") as log:
            ship.update(self.state)
        self.assertTrue(any("PR #23 图库样式" in call.args[0] for call in log.call_args_list))
        ship.service.assert_not_called()
        ship.worker.assert_called_once()

    def test_squash_and_direct_push(self):
        self.git.return_value = "修复分类 (#45)\n\n详情"
        self.assertEqual(ship.release_label(Path("."), self.new), "PR #45 修复分类")
        self.git.return_value = "Update gallery"
        self.assertEqual(ship.release_label(Path("."), self.new), "main Update gallery")

    def test_initial(self):
        ship.head.return_value = self.state["sha"]
        self.state["initial_release"] = True
        ship.update(self.state)
        ship.update(self.state)
        self.assertEqual(ship.service.call_count, 3)
        self.assertFalse(self.state["initial_release"])
        ship.worker.assert_called_once()

    def test_no_change(self):
        ship.head.return_value = self.state["sha"]
        ship.update(self.state)
        ship.ci.assert_not_called()
        ship.service.assert_not_called()

    def test_pending_ci(self):
        ship.ci.return_value = False
        ship.update(self.state)
        ship.build.assert_not_called()

    def test_advanced(self):
        ship.head.side_effect = [self.new, "b" * 40]
        ship.update(self.state)
        ship.service.assert_not_called()
        ship.worker.assert_not_called()

    def test_partial(self):
        ship.service.side_effect = ["api", RuntimeError("failed")]
        with self.assertRaises(RuntimeError):
            ship.update(self.state)
        self.assertEqual(self.state["sha"], "0" * 40)
        ship.service.side_effect = lambda n, *_: n
        ship.update(self.state)
        self.assertEqual(ship.service.call_count, 4)
        self.assertEqual(self.state["sha"], self.new)
        ship.worker.assert_called_once()

    def test_protected_diff_waits_for_review_without_spending_retries(self):
        self.state.update(pending=self.new, tries=2)
        with patch.object(ship, "ANCHOR", "b" * 40, create=True):
            ship.build.side_effect = ship.ReviewRequired()
            ship.update(self.state)
            ship.update(self.state)
            self.assertEqual(self.state["tries"], 2)
            self.assertEqual(self.state["review_anchor"], ship.ANCHOR)
            self.assertEqual(self.state["sha"], "0" * 40)
            ship.build.assert_called_once()
            ship.service.assert_not_called()
            ship.worker.assert_not_called()
            ship.ANCHOR = self.new
            ship.ci.return_value = False
            ship.update(self.state)
            ship.build.assert_called_once()
            ship.ci.return_value = True
            ship.build.side_effect = None
            ship.update(self.state)
            self.assertEqual(ship.build.call_count, 2)
            self.assertNotIn("review_anchor", self.state)
            self.assertEqual(self.state["sha"], self.new)

    def test_new_commit_still_checks_protected_paths(self):
        with patch.object(ship, "ANCHOR", "b" * 40, create=True):
            self.state.update(pending="c" * 40, tries=0, review_anchor=ship.ANCHOR)
            ship.build.side_effect = ship.ReviewRequired()
            ship.update(self.state)
            ship.build.assert_called_once()
            self.assertEqual(self.state["pending"], self.new)
            self.assertEqual(self.state["tries"], 0)
            ship.service.assert_not_called()
            ship.worker.assert_not_called()

    def test_worker_error(self):
        ship.worker.side_effect = RuntimeError("worker unavailable")
        for _ in range(3):
            with self.assertRaises(RuntimeError):
                ship.update(self.state)
        ship.update(self.state)
        self.assertEqual(self.state["sha"], "0" * 40)
        self.assertEqual(ship.worker.call_count, 3)
        self.assertEqual(ship.service.call_count, 3)

    def test_switch(self):
        ship.update(self.state)
        ship.update(self.state)
        self.assertEqual(self.state["sha"], self.new)
        self.assertEqual(ship.service.call_count, 3)
        ship.worker.assert_called_once()

    def test_changes_between_services(self):
        ship.head.side_effect = [self.new] * 3 + ["b" * 40]
        ship.update(self.state)
        self.assertEqual(ship.service.call_count, 1)
        ship.worker.assert_not_called()
        self.assertEqual(self.state["sha"], "0" * 40)

    def test_access_redirect_requires_exact_origin(self):
        env = {
            f"RELEASE_{name}_ORIGIN": f"https://{name.lower()}.invalid"
            for name in ("API", "ACCESS", "ADMIN", "SITE")
        }
        with patch.dict(ship.os.environ, env), patch("httpx.get") as get:
            get.side_effect = [
                Mock(status_code=status, headers={"location": "https://access.invalid.evil.invalid/"})
                for status in (200, 403, 200, 302)
            ]
            with self.assertRaisesRegex(RuntimeError, "Access"):
                self.stack_healthy()

    def test_prepare_allowlist(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target = root / "build"

            def git(args, **kwargs):
                if args[1] == "status":
                    return b""
                if args[1] == "rev-parse":
                    return b"d" * 40
                self.assertEqual(args[1], "show")
                return args[2].encode()

            with (
                patch.object(prepare.subprocess, "check_output", side_effect=git),
                patch.object(prepare, "public_ca", return_value=b"mock-ca"),
            ):
                prepare.prepare(target, root / "ca.pem")
                self.assertEqual((target / "anchor.txt").read_text().strip(), "d" * 40)
                self.assertEqual((target / "admin/deploy/prod-ca-2021.crt").read_bytes(), b"mock-ca")
                self.assertTrue((target / "api/app/cloud_entry.py").is_file())
                self.assertFalse((target / "site-public-key.txt").exists())
                with self.assertRaises(FileExistsError):
                    prepare.prepare(target, root / "ca.pem")

    def test_package_services(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "backend"
            context = root / "context"
            for source, name in prepare.sources():
                if source.startswith("deploy/cloud/"):
                    output = context / name
                    output.parent.mkdir(exist_ok=True, parents=True)
                    output.write_bytes((prepare.ROOT / source).read_bytes())
            cert = context / "admin/deploy/prod-ca-2021.crt"
            cert.parent.mkdir()
            cert.write_bytes(b"mock-ca")
            (context / "admin/unlisted.txt").write_bytes(b"ignored")
            for name in (
                "admin/dist/index.html",
                "app/services/seed.json",
                "requirements.txt",
                "requirements-publisher.txt",
                "requirements-access.txt",
                ".dockerignore",
                "Dockerfile.railway",
                "scripts/search_worker.py",
                "scripts/publish_r2.py",
                "railway.publisher.toml",
                "railway.toml",
                ".env",
                "deploy/start-api.sh",
            ):
                output = src / name
                output.parent.mkdir(exist_ok=True, parents=True)
                if name.endswith(".sh"):
                    output.write_bytes("# 初始化头像目录\r\napp.production:create_production".encode())
                else:
                    output.write_text(name)
            with patch.object(pack, "ROOT", context):
                for service in ("api", "publisher", "admin"):
                    folder = root / service
                    pack.package(src, folder, service)
                    self.assertEqual((folder / "deploy/prod-ca-2021.crt").read_bytes(), b"mock-ca")
                    self.assertFalse((folder / ".env").exists())
                    self.assertFalse((folder / "unlisted.txt").exists())
            self.assertTrue((root / "admin/supervise.py").is_file())
            self.assertEqual(
                (root / "api/deploy/start-api.sh").read_bytes(), "# 初始化头像目录\napp.cloud_entry:create_app".encode()
            )
            self.assertEqual((root / "publisher/railway.toml").read_text(), "railway.publisher.toml")
            self.assertFalse((root / "publisher/app/cloud_entry.py").exists())

    def test_reject_private_key(self):
        with tempfile.TemporaryDirectory() as td:
            ca = Path(td) / "invalid.pem"
            ca.write_text("-----BEGIN CERTIFICATE-----\nQQ==\n-----END CERTIFICATE-----\nextra data")
            with self.assertRaises(ValueError):
                prepare.public_ca(ca)


if __name__ == "__main__":
    unittest.main()
