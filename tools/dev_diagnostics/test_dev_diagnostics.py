"""Controlled metadata and loopback tests. No installed frontend or DB required."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("diagnostics", Path(__file__).with_name("check.py"))
assert spec is not None and spec.loader is not None
diag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diag)


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(diag, "ROOT", self.root))

    def write(self, path, contents=""):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(contents, encoding="utf-8")
        return file

    def frontend(self):
        project = {"dependencies": {"@demo/ui": "^1"}, "devDependencies": {"vite": "^7"}}
        packages: dict[str, object] = {"": project}
        for name, v in (("@demo/ui", "1.0.0"), ("vite", "7.3.6")):
            package = f"node_modules/{name}"
            packages[package] = {"version": v}
            self.write(f"frontend/{package}/package.json", json.dumps(packages[package]))
        self.write("frontend/package.json", json.dumps(project))
        self.write("frontend/package-lock.json", json.dumps({"packages": packages}))
        self.write("frontend/node_modules/vite/bin/vite.js", "throw Error('do not run')")

    def test_frontend_lock_and_bad_metadata(self):
        self.frontend()
        self.assertEqual(diag.frontend()[0], diag.OK)
        for invalid in ('{"version":"private-value"}', "broken"):
            self.write("frontend/node_modules/@demo/ui/package.json", invalid)
            status, message = diag.frontend()
            self.assertEqual(status, diag.FAIL)
            self.assertIn("@demo/ui", message)
            self.assertNotIn("private-value", message)
        self.write("frontend/package-lock.json", "{}")
        self.assertEqual(diag.frontend()[0], diag.FAIL)

    def test_venv_layout_and_binary_extra(self):
        self.write("backend/requirements.txt", "psycopg[binary]==3.3.11\n")
        self.assertEqual(diag.backend(False, False)[0], diag.FAIL)
        self.assertEqual(diag.backend(False, True)[0], diag.WARN)
        for windows, python, lib in ((True, "Scripts/python.exe", "Lib"), (False, "bin/python", "lib/python3.11")):
            self.write(f".venv/{python}")
            self.write(".venv/pyvenv.cfg", "version_info = 3.11\n")
            self.write(f".venv/{lib}/site-packages/psycopg-3.3.11.dist-info/METADATA")
            status, message = diag.backend(windows, True)
            self.assertEqual(status, diag.FAIL)
            self.assertIn("psycopg-binary", message)
            self.write(f".venv/{lib}/site-packages/psycopg_binary-3.3.11.dist-info/METADATA")
            self.assertEqual(diag.backend(windows, False)[0], diag.OK)
            self.write(".venv/pyvenv.cfg", "version = 3.12.0\n")
            self.assertEqual(diag.backend(windows, True)[0], diag.FAIL)

    def test_no_project_executable_or_inherited_preloads(self):
        with patch.object(diag.shutil, "which", return_value=str(self.write("bin/node"))), \
                patch.object(diag.subprocess, "run") as command:
            self.assertEqual(diag.version("node"), ())
            command.assert_not_called()
        with patch.dict(os.environ, NODE_OPTIONS="--require=private", NAIWA_DB_PASSWORD="private"), \
                patch.object(diag, "executable", return_value=Path(sys.executable)), \
                patch.object(diag.subprocess, "run") as command:
            command.return_value.returncode = 0
            command.return_value.stdout = b"uv 0.13.9 (private)\n"
            self.assertEqual(diag.version("uv"), (0, 13, 9))
            self.assertNotIn("private", str(command.call_args.kwargs["env"]))
            self.assertEqual(command.call_args.args[0][1:], ["--version"])
            command.return_value.stdout = b"/home/private/v24.0.0"
            self.assertEqual(diag.version("node"), ())

    def test_versions_and_platforms(self):
        with patch.object(diag, "executable", return_value=None):
            for node, expected in (((20, 18), diag.FAIL), ((20, 19), diag.WARN), ((21, 4), diag.FAIL),
                                   ((22, 11), diag.FAIL), ((22, 12), diag.WARN), ((24, 1), diag.OK)):
                self.assertEqual(next(diag.runtimes(node, (), ()))[0], expected)
        for platform, host in (("win32", "Windows"), ("darwin", "macOS"), ("linux", "WSL")):
            with patch.object(sys, "platform", platform), patch.dict(os.environ, WSL_INTEROP="private"):
                self.assertEqual(diag.system(), host)

    def test_loopback_port_busy_then_released(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            listener.listen(1)
            self.assertNotEqual(diag.port_state(port), "可绑定")
        self.assertEqual(diag.port_state(port), "可绑定")

    @unittest.skipUnless(sys.platform == "linux", "Check Linux wildcard bind semantics")
    def test_reserved_wildcard_port(self):
        with socket.socket() as reserved:
            reserved.bind(("0.0.0.0", 0))
            self.assertEqual(diag.port_state(reserved.getsockname()[1]), "已占用")

    def test_port_probe_never_listens_or_connects(self):
        with patch.object(socket, "socket") as constructor:
            probe = constructor.return_value.__enter__.return_value
            self.assertEqual(diag.port_state(8000), "可绑定")
            probe.bind.assert_called_once_with(("127.0.0.1", 8000))
            probe.listen.assert_not_called()
            probe.connect.assert_not_called()

    def test_only_probe_requested_preview_ports(self):
        self.enterContext(patch.object(diag, "version", return_value=(24, 1, 0)))
        self.enterContext(patch.object(diag, "executable", return_value=None))
        with patch.object(diag, "port_state", return_value="可绑定") as probe:
            messages = list(diag.checks("demo", "Linux", [5184, 8117]))
            self.assertEqual([call.args[0] for call in probe.call_args_list], [5184, 8117])
            self.assertTrue(any("Git" in msg and state == diag.FAIL for state, msg in messages))
        for args in (["--mode", "postgres", "--preview-ports", "5184", "8117"],
                     ["--preview-ports", "2000", "2000"], ["--preview-ports", "0", "65536"]):
            with patch.object(sys, "argv", ["check.py", *args]), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exit_code:
                    diag.main()
                self.assertEqual(exit_code.exception.code, 2)

    def test_modes_and_exit_codes(self):
        self.frontend()
        self.write("backend/requirements.txt", "uvicorn==0.58.0")
        self.write(".env", "NAIWA_DB_PASSWORD=private")
        for paths in diag.ENTRIES.values():
            for path in paths:
                self.write(path, "raise RuntimeError('do not import')")
        self.enterContext(patch.object(diag, "version", return_value=(24, 1, 0)))
        self.enterContext(patch.object(diag, "executable", return_value=None))
        self.enterContext(patch.object(diag, "system", return_value="WSL"))
        for mode, occupied, expected in (("demo", (), 0), ("mock", (8000,), 1), ("postgres", (5432, 8765), 0)):
            out = io.StringIO()
            with patch.object(sys, "argv", ["check.py", "--mode", mode]), redirect_stdout(out), \
                    patch.object(diag, "port_state", side_effect=lambda p: "已占用" if p in occupied else "可绑定"):
                self.assertEqual(diag.main(), expected)
            self.assertEqual("5432" in out.getvalue(), mode == "postgres")
            self.assertEqual("node.exe" in out.getvalue(), mode == "postgres")
            self.assertNotIn("private", out.getvalue())
            self.assertNotIn(str(self.root), out.getvalue())

    def test_browser_restrictions_only_apply_to_the_web_port(self):
        # Use the real port list without probing the host or running version checks.
        with patch.object(diag, "ROOT", Path(__file__).resolve().parents[2]), \
                patch.object(diag, "checks", return_value=[]) as checks:
            with patch.object(sys, "argv", ["check.py", "--preview-ports", "6000", "8117"]), \
                    redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as exc:
                    diag.main()
                self.assertEqual(exc.exception.code, 2)
                self.assertIn("浏览器会拦截网站端口 6000", err.getvalue())
                self.assertIn("--preview-ports 5184 8117", err.getvalue())
                checks.assert_not_called()
            with patch.object(sys, "argv", ["check.py", "--preview-ports", "5184", "6000"]), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(diag.main(), 0)
                self.assertEqual(checks.call_args.args[2], [5184, 6000])


if __name__ == "__main__":
    unittest.main()
