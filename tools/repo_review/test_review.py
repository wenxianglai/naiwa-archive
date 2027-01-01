"""Run the CLI against disposable Git repositories, including a dirty checkout."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("review.py").resolve()


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Never inherit a caller's index, object database, hooks or signing config.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, PYTHONUTF8="1")
        self.git("init", "-q", "-b", "main", "--template=")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Reviewer")
        self.commit({"docs/shared": "original", "docs/old": "before rename"})
        self.git("branch", "base")

    def git(self, *args):
        return subprocess.check_output(["git", *args], env=self.env, cwd=self.root)

    def commit(self, files):
        for name, data in files.items():
            path = self.root / name
            if data is None:
                path.unlink()
            else:
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(data, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")

    def check(self, *args, code=0):
        proc = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root, env=self.env,
                              capture_output=True, encoding="utf-8")
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def test_stale_branch_and_base_only_files(self):
        self.commit({"docs/shared": "on main", "deploy/only-main": "main"})
        self.git("switch", "-qc", "pr", "base")
        self.commit({"docs/shared": None, "docs/added": "pr"})
        out = self.check("--base", "main", "pr", "--scope", "pr=docs/")
        self.assertIn("领先 1 个提交 · 落后 1 个提交", out)
        self.assertIn("与基线新增改动的交集 'docs/shared' (D / M)", out)
        self.assertNotIn("only-main", out)

    def test_rename_both_ends_and_scope_boundary(self):
        self.git("switch", "-qc", "move")
        self.commit({"docs/old": None, "deploy/new file": "before rename", "docs2/a": "side"})
        self.git("switch", "-qc", "modify", "base")
        self.commit({"docs/old": "new", "deploy/new file": "different"})
        out = self.check("--base", "main", "move", "modify", "--scope", "move=docs/",
                         "--scope", "move=docs2/a", code=1)
        self.assertIn("'deploy/new file' 移入 ← 'docs/old' [生产敏感] [超出范围]", out)
        self.assertIn("'docs/old' (移出", out)
        self.assertIn("'deploy/new file' (移入", out)
        out = self.check("--base", "main", "move", "--scope", "move=docs/", code=1)
        self.assertIn("'docs2/a' A [超出范围]", out)
        self.assertIn("路径共 2 项", out)

    def test_file_directory_and_shared_commits(self):
        self.git("switch", "-qc", "first")
        self.commit({"docs/one": "common"})
        self.git("switch", "-qc", "second")
        self.commit({"new": "file"})
        self.git("switch", "-qc", "third", "first")
        self.commit({"new/a/b": "nested"})
        out = self.check("--base", "base", "first", "second", "third")
        self.assertIn("'second' 包含 'first' 的全部待审提交", out)
        self.assertIn("共享 1 个基线外提交", out)
        self.assertIn("文件与目录 'new' ↔ 'new/a/b'", out)

    def test_release_directory_replaced_by_file_and_intermixed_scopes(self):
        self.commit({"deploy": "file", "deployment": "unrelated"})
        out = self.check("--base", "base", "main", "--scope", "main=deploy",
                         "base", "--scope", "base=docs/", code=1)
        self.assertIn("'deploy' A [生产敏感]", out)
        self.assertIn("'deployment' A [超出范围]", out)

    def test_read_only_and_merged(self):
        self.commit({"README.md": "changed"})
        (self.root / "docs/shared").write_text("staged")
        self.git("add", "docs/shared")
        (self.root / "docs/old").write_text("unstaged")
        index = self.root / ".git/index"
        before = (index.read_bytes(), self.git("show-ref"), self.git("symbolic-ref", "HEAD"))
        out = self.check("--base", "main", "base", "HEAD")
        self.assertIn("基线已包含该提交", out)
        self.assertIn("路径交集 未发现", out)
        self.assertNotIn("docs/", out)
        self.assertEqual(before, (index.read_bytes(), self.git("show-ref"), self.git("symbolic-ref", "HEAD")))
        self.assertEqual((self.root / "docs/old").read_text(), "unstaged")

    @unittest.skipIf(os.name == "nt", "Windows does not allow control characters in names")
    def test_quoted_names(self):
        self.commit({"docs/中文\tfile\nwith space": "text"})
        out = self.check("--base", "base", "main", "--scope", "main=docs/")
        self.assertIn(r"'docs/中文\tfile\nwith space' A", out)

    def test_invalid_input_and_unrelated_histories(self):
        self.git("tag", "base")
        for ref in ("missing", "base", "HEAD:docs", "main..HEAD"):
            with self.subTest(ref=ref):
                self.assertIn("无法唯一解析", self.check("--base", "main", ref, code=2))
        for scope in ("typo=docs/", "HEAD=../", "HEAD=/"):
            self.assertIn("范围", self.check("--base", "main", "HEAD", "--scope", scope, code=2))
        self.git("switch", "-q", "--orphan", "separate")
        self.commit({"new": "separate"})
        self.assertIn("找不到共同祖先", self.check("--base", "main", "separate", code=2))


if __name__ == "__main__":
    unittest.main()
