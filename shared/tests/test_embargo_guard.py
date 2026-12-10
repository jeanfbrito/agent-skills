"""embargo-guard.sh text: a check that cannot run is a block, not a pass."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "embargo-guard.sh"


class EmbargoTextTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "deny").write_text("# comment\ntext secret project\ntext two  spaces\nref wip/*\n")

    def guard(self, *args):
        env = {**os.environ, "EMBARGO_DENYLIST": str(self.tmp / "deny")}
        return subprocess.run(["bash", str(SCRIPT), "text", *args], capture_output=True, text=True, env=env)

    def body(self, text):
        path = self.tmp / "body.md"
        path.write_text(text)
        return str(path)

    def test_a_clean_text_passes(self):
        self.assertEqual(self.guard(self.body("nothing to see")).returncode, 0)

    def test_a_listed_string_is_blocked_in_any_case(self):
        self.assertEqual(self.guard(self.body("about the Secret Project")).returncode, 1)

    def test_a_rule_keeps_its_spaces(self):
        self.assertEqual(self.guard(self.body("it has two  spaces here")).returncode, 1)
        self.assertEqual(self.guard(self.body("it has two spaces here")).returncode, 0)

    def test_a_file_that_cannot_be_read_is_blocked(self):
        r = self.guard(str(self.tmp / "typo.md"))
        self.assertEqual(r.returncode, 1, r.stderr)

    def test_no_file_is_a_usage_error(self):
        self.assertEqual(self.guard().returncode, 2)


if __name__ == "__main__":
    unittest.main()
