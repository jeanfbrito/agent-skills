"""gn.py record and note: the journal survives a failed write, and a date is a date."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

GN = Path(__file__).resolve().parents[1] / "gn.py"


class JournalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        with mock.patch.dict(os.environ, {"GOOD_NIGHT_HOME": tmp.name}):  # gn reads it at import
            spec = importlib.util.spec_from_file_location("gn_under_test", GN)
            self.gn = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.gn)

    def entry(self, day):
        fill = {"scale": lambda q: q["min"], "number": lambda q: 1, "bool": lambda q: True,
                "multi": lambda q: [], "text": lambda q: "x"}
        answers = {q["id"]: fill[q["type"]](q) for _, q in self.gn.all_questions()}
        path = self.home / f"entry-{day}.json"
        path.write_text(json.dumps({"date": day, "answers": answers}))
        return SimpleNamespace(entry=str(path), replace=False)

    def record(self, day):
        self.gn.cmd_record(self.entry(day))

    def test_a_failed_write_keeps_the_earlier_entries(self):
        self.record("2026-12-01")
        second = self.entry("2026-12-02")  # written before the disk is "full"
        real = Path.write_text

        def disk_full(path, data, *args, **kw):
            real(path, data[:5], *args, **kw)
            raise OSError(28, "No space left on device")

        with mock.patch.object(Path, "write_text", disk_full), self.assertRaises(OSError):
            self.gn.cmd_record(second)
        self.assertEqual([r["date"] for r in self.gn.journal()], ["2026-12-01"])

    def test_a_second_day_is_added_and_a_day_is_not_overwritten(self):
        self.record("2026-12-01")
        self.record("2026-12-02")
        with self.assertRaises(SystemExit):
            self.record("2026-12-02")
        self.assertEqual([r["date"] for r in self.gn.journal()], ["2026-12-01", "2026-12-02"])
        self.assertEqual(self.gn.JOURNAL.stat().st_mode & 0o777, 0o600)

    def test_a_bad_date_is_refused(self):
        with self.assertRaises(SystemExit):
            self.record("yesterday")
        self.assertFalse(self.gn.JOURNAL.exists())
        note = self.home / "n.md"
        note.write_text("".join(f"## {h}\n\n" for h in self.gn.NOTE_SECTIONS))
        with self.assertRaises(SystemExit):
            self.gn.cmd_note(SimpleNamespace(file=str(note), date="../escape", replace=False))
        self.assertFalse((self.home / "escape.md").exists())


if __name__ == "__main__":
    unittest.main()
