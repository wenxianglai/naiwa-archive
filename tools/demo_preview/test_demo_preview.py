"""Exercise the launcher without starting the application or using a real gallery."""
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.demo_preview import run


class DemoPreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_stage_selects_only_tracked_demo_inputs_and_keeps_working_edits(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        self.enterContext(patch.object(run, "ROOT", repo))
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.enterContext(patch.dict(os.environ, env, clear=True))
        subprocess.run(["git", "init", "-q", "--template="], cwd=repo, check=True)
        demo = "frontend/demo/library.py"
        for name in (demo, "inbox/523.jpg", "storage/pic.png", "backend/tests/test_dummy.py"):
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture")
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        (repo / demo).write_text("edited")
        (repo / ".env").write_text("unused")
        (repo / "frontend/demo/activity.json").write_text("untracked")
        staged = self.tmp / "copy"
        run.stage(staged)
        self.assertEqual([p for p in staged.rglob("*") if p.is_file()], [staged / demo])
        self.assertEqual((staged / demo).read_text(), "edited")

    def test_child_configuration_is_separate(self):
        private = dict(NAIWA_DB_NAME="old", NAIWA_SEARCH_URL="old", NAIWA_MOCK_PASSWORD="old",
                       VITE_TURNSTILE_SITE_KEY="old", NODE_OPTIONS="old", NAIWA_YOLO_MODELS="old")
        with patch.dict(os.environ, private):
            env = run.environment(self.tmp, 5184)
        self.assertNotIn("old", env.values())
        self.assertEqual(env["NAIWA_ORIGINS"], "http://127.0.0.1:5184")
        self.assertEqual(env["VITE_NAIWA_DATA"], "demo")
        self.assertEqual(Path(env["NAIWA_YOLO_MODELS"]).parent, self.tmp)
        self.assertEqual(Path(env["TMPDIR"]), self.tmp)

    def test_busy_or_invalid_ports_stop_before_copying(self):
        with socket.create_server((run.HOST, 0)) as existing, patch.object(run, "stage") as stage:
            port = str(existing.getsockname()[1])
            for web, api in [(port, "8117"), ("5184", "5184"), ("0", "8117"), ("5184", "65536")]:
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exit_code:
                    run.main(["--web-port", web, "--api-port", api])
                self.assertEqual(exit_code.exception.code, 2)
            stage.assert_not_called()
            self.assertEqual(existing.getsockname()[1], int(port))

    def test_restricted_web_ports_fail_before_binding(self):
        with patch.object(run.socket, "create_server", side_effect=AssertionError("unexpected bind")):
            for port, api, suggestion in (("1719", "8117", "5184"), ("6000", "8117", "5184"),
                                          ("6667", "8117", "5184"), ("10080", "5184", "5185")):
                for flags in ([], ["--check"]):
                    with self.subTest(port=port, flags=flags), redirect_stderr(io.StringIO()) as err:
                        with self.assertRaises(SystemExit) as exc:
                            run.main(["--web-port", port, "--api-port", api, *flags])
                        self.assertEqual(exc.exception.code, 2)
                        self.assertIn(f"浏览器会拦截网站端口 {port}", err.getvalue())
                        self.assertIn(f"--web-port {suggestion}", err.getvalue())

    def test_browser_restrictions_do_not_apply_to_proxied_api(self):
        with patch.object(run.socket, "create_server") as bind, \
                patch.object(run, "stage", side_effect=RuntimeError("stop before launch")):
            with self.assertRaisesRegex(RuntimeError, "stop before launch"):
                run.main(["--web-port", "5184", "--api-port", "6000", "--check"])
            self.assertEqual([call.args[0] for call in bind.call_args_list],
                             [(run.HOST, 5184), (run.HOST, 6000)])

    def test_unrelated_gallery_must_not_report_ready(self):
        wrong = {"temporary": True, "storage": str(self.tmp.parent / "other"), "waiting": 0}
        with patch.object(run, "get", return_value=json.dumps(wrong)) as request:
            with self.assertRaisesRegex(RuntimeError, "临时图库"):
                run.check_gallery(5184, self.tmp)
            request.assert_called_once_with(5184, "/admin/status")

    def test_status_count_and_image_are_checked_through_the_web_port(self):
        source = self.tmp / "frontend/demo/library.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"pictures":[{"id":3}]}')
        status = json.dumps({"temporary": True, "storage": str(self.tmp / "media"), "waiting": 0})
        for count, image in [(1, b"\xff\xd8\xff"), (2, b"\xff\xd8\xff"), (1, b"<html>")]:
            page = json.dumps({"total": count, "data": [{"id": 3}]})
            with patch.object(run, "get", side_effect=[status, page, image]) as request:
                if count == 1 and image.startswith(b"\xff"):
                    self.assertEqual(run.check_gallery(5184, self.tmp), 1)
                    request.assert_called_with(5184, "/api/v1/memes/3/image?size=320")
                else:
                    with self.assertRaises(RuntimeError):
                        run.check_gallery(5184, self.tmp)

    def test_startup_failure_reaps_the_child(self):
        with patch.object(run.subprocess, "Popen") as spawn:
            child = spawn.return_value
            child.poll.return_value = None
            child.wait.side_effect = [subprocess.TimeoutExpired("api", 5), 0]
            with self.assertRaisesRegex(RuntimeError, "Vite"):
                with run.process("api", cwd=self.tmp, env={}):
                    raise RuntimeError("Vite")
            child.terminate.assert_called_once()
            child.kill.assert_called_once()
            self.assertEqual(child.wait.call_count, 2)
