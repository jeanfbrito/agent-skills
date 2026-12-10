"""worktree-deps.sh: a new worktree gets clones of the main checkout's dependencies."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "worktree-deps.sh"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


@unittest.skipUnless(sys.platform == "darwin", "clonefile(2) is macOS only")
class WorktreeDepsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / "main"
        (self.main / "workspaces/w").mkdir(parents=True)
        (self.main / ".yarn").mkdir()
        (self.main / ".yarn/releases").write_text("tracked so .yarn exists in a worktree\n")
        (self.main / "workspaces/w/package.json").write_text("{}\n")
        (self.main / "yarn.lock").write_text("lock 1\n")
        (self.main / ".gitignore").write_text("node_modules/\n.yarn/install-state.gz\n")
        git(self.main, "init", "-q", "-b", "main")
        git(self.main, "add", "-A")
        git(self.main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        (self.main / "node_modules/a").mkdir(parents=True)
        (self.main / "node_modules/a/index.js").write_text("module.exports = 1\n")
        (self.main / "workspaces/w/node_modules/b").mkdir(parents=True)
        (self.main / "workspaces/w/node_modules/b/index.js").write_text("b\n")
        (self.main / ".yarn/install-state.gz").write_bytes(b"state")
        hook = self.main / ".git/hooks/post-checkout"
        hook.write_text(f'#!/bin/sh\nexec bash "{SCRIPT}" "$@"\n')
        hook.chmod(0o755)

    def add(self, name, *extra):
        return git(self.main, "worktree", "add", "-q", *extra, str(self.root / name))

    def test_a_new_worktree_gets_clones(self):
        out = self.add("wt", "-b", "b1")
        wt = self.root / "wt"
        self.assertFalse((wt / "node_modules").is_symlink())
        self.assertEqual((wt / "node_modules/a/index.js").read_text(), "module.exports = 1\n")
        self.assertEqual((wt / "workspaces/w/node_modules/b/index.js").read_text(), "b\n")
        self.assertEqual((wt / ".yarn/install-state.gz").read_bytes(), b"state")
        self.assertIn("cloned node_modules", out.stdout + out.stderr)
        self.assertNotIn("differs", out.stdout + out.stderr)

    def test_a_clone_does_not_change_the_source(self):
        self.add("wt", "-b", "b1")
        (self.root / "wt/node_modules/a/index.js").write_text("patched\n")
        self.assertEqual((self.main / "node_modules/a/index.js").read_text(), "module.exports = 1\n")

    def test_a_different_lockfile_asks_for_the_install(self):
        git(self.main, "checkout", "-qb", "other")
        (self.main / "yarn.lock").write_text("lock 2\n")
        git(self.main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "lock 2")
        git(self.main, "checkout", "-q", "main")
        out = git(self.main, "worktree", "add", "-q", str(self.root / "wt"), "other")
        self.assertIn("yarn.lock differs", out.stdout + out.stderr)

    def test_a_worktree_installed_from_the_same_lockfile_is_the_source(self):
        git(self.main, "checkout", "-qb", "other")
        (self.main / "yarn.lock").write_text("lock 2\n")
        git(self.main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "lock 2")
        git(self.main, "checkout", "-q", "main")
        git(self.main, "worktree", "add", "-q", str(self.root / "wt1"), "other")
        wt1 = self.root / "wt1"
        # Simulate `yarn install` in wt1: new content, install state newer than the lockfile.
        (wt1 / "node_modules/a/index.js").write_text("installed in wt1\n")
        (wt1 / ".yarn/install-state.gz").write_bytes(b"wt1 state")
        later = (wt1 / "yarn.lock").stat().st_mtime + 10
        os.utime(wt1 / ".yarn/install-state.gz", (later, later))
        out = git(self.main, "worktree", "add", "-q", "-b", "b2", str(self.root / "wt2"), "other")
        self.assertEqual((self.root / "wt2/node_modules/a/index.js").read_text(), "installed in wt1\n")
        self.assertNotIn("differs", out.stdout + out.stderr)

    def test_a_clone_from_another_lockfile_is_no_source_before_its_install(self):
        git(self.main, "checkout", "-qb", "other")
        (self.main / "yarn.lock").write_text("lock 2\n")
        git(self.main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "lock 2")
        git(self.main, "checkout", "-q", "main")
        git(self.main, "worktree", "add", "-q", str(self.root / "wt1"), "other")
        wt1 = self.root / "wt1"
        # An old worktree restored by hand: its lockfile predates the source's install.
        subprocess.run(["rm", "-rf", str(wt1 / "node_modules"), str(wt1 / ".yarn/install-state.gz")], check=True)
        os.utime(wt1 / "yarn.lock", (0, 0))
        subprocess.run(["bash", str(SCRIPT)], cwd=wt1, capture_output=True, check=True)
        out = git(self.main, "worktree", "add", "-q", "-b", "b2", str(self.root / "wt2"), "other")
        self.assertIn(f"from {self.main};", out.stdout + out.stderr)

    def test_a_branch_switch_in_a_worktree_does_nothing(self):
        self.add("wt", "-b", "b1")
        wt = self.root / "wt"
        subprocess.run(["rm", "-rf", str(wt / "node_modules")], check=True)
        git(wt, "checkout", "-qb", "b2")
        self.assertFalse((wt / "node_modules").exists())

    def test_no_arguments_restores_an_existing_worktree(self):
        self.add("wt", "-b", "b1")
        wt = self.root / "wt"
        subprocess.run(["rm", "-rf", str(wt / "node_modules")], check=True)
        r = subprocess.run(["bash", str(SCRIPT)], cwd=wt, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((wt / "node_modules/a/index.js").exists())

    def test_no_source_still_lets_the_checkout_pass(self):
        subprocess.run(["rm", "-rf", str(self.main / "node_modules")], check=True)
        self.add("wt", "-b", "b1")
        self.assertFalse((self.root / "wt/node_modules").exists())


if __name__ == "__main__":
    unittest.main()
