"""branch-audit.sh: a branch with commits that the base does not have is never MERGED."""
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "branch-audit.sh"


def git(cwd, *args, **kw):
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True, **kw).stdout


class BranchAuditTest(unittest.TestCase):
    def test_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            git(tmp, "init", "-q", "-b", "main", "--bare", "origin.git")
            git(tmp, "init", "-q", "-b", "main", "work")
            git(work, "remote", "add", "origin", "../origin.git")
            git(work, "commit", "-q", "--allow-empty", "-m", "base")
            # 500 commits: `git cherry` then writes more than once, and `grep -q` under pipefail
            # read the broken pipe as "no unmerged patch" (a branch 400 commits ahead was MERGED).
            stream = []
            for i in range(1, 501):
                msg, body = f"c{i}\n", f"x{i}\n"
                stream.append(f"commit refs/heads/big\ncommitter t <t@t> {1700000000 + i} +0000\n"
                              f"data {len(msg)}\n{msg}" + ("from refs/heads/main\n" if i == 1 else "")
                              + f"M 100644 inline f{i}.txt\ndata {len(body)}\n{body}\n")
            git(work, "fast-import", "--quiet", input="".join(stream))
            # a rebase merge: the patch is in the base, the commit is not
            git(work, "checkout", "-q", "-b", "picked")
            (work / "p.txt").write_text("p\n")
            git(work, "add", "p.txt")
            git(work, "commit", "-q", "-m", "picked")
            git(work, "checkout", "-q", "main")
            git(work, "commit", "-q", "--allow-empty", "-m", "main moves")
            git(work, "cherry-pick", "picked")
            git(work, "branch", "same", "main")
            git(work, "push", "-q", "origin", "main", "big", "picked", "same")
            out = subprocess.run(["bash", str(SCRIPT)], cwd=work, capture_output=True, text=True, check=True).stdout
            groups = {line.split("\t")[1]: line.split("\t")[0] for line in out.splitlines()}
            self.assertEqual(groups, {"main": "MERGED", "same": "MERGED", "picked": "MERGED", "big": "OPEN"})


if __name__ == "__main__":
    unittest.main()
