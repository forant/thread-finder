import tempfile
import unittest
from pathlib import Path

from helpers import make_thread
from src.cli import main
from src.core.project import load_project
from src.core.scoring import analyze
from src.core.store import ReviewStore


class CliStatusTests(unittest.TestCase):
    """Exercises the CLI the way real runs do: separate invocations, one db."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "cli.db")
        # Seed one opportunity directly (scan would need the network).
        project = load_project("cycling")
        t = make_thread("How do I calculate my FTP?", subreddit="Zwift")
        t.id, t.stable_id = "reddit:t3_cli", "t3_cli"
        with ReviewStore(self.db) as s:
            s.upsert_scan([analyze(t, project)])

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        return main(["--db", self.db, *argv])

    def test_mark_reviewed_persists_across_runs(self):
        rc = self.run_cli("status", "mark-reviewed", "t3_cli")
        self.assertEqual(rc, 0)
        with ReviewStore(self.db) as s:  # separate "run"
            self.assertEqual(s.get("reddit:t3_cli")["status"], "reviewed")

    def test_note_then_acted_with_outcome(self):
        self.run_cli("status", "note", "t3_cli", "answered with a zones explainer")
        self.run_cli("status", "mark-acted", "t3_cli", "--outcome", "no link, pure help")
        with ReviewStore(self.db) as s:
            row = s.get("reddit:t3_cli")
        self.assertEqual(row["notes"], "answered with a zones explainer")
        self.assertEqual(row["status"], "acted")
        self.assertEqual(row["outcome"], "no link, pure help")

    def test_partial_id_resolution_and_reset(self):
        self.run_cli("status", "dismiss", "t3_cli")
        with ReviewStore(self.db) as s:
            self.assertEqual(s.get("reddit:t3_cli")["status"], "dismissed")
        self.run_cli("status", "reset", "t3_cli")
        with ReviewStore(self.db) as s:
            self.assertEqual(s.get("reddit:t3_cli")["status"], "new")

    def test_list_runs_cleanly(self):
        self.assertEqual(self.run_cli("status", "list", "--project", "cycling"), 0)

    def test_ambiguous_or_missing_id_fails(self):
        self.assertEqual(self.run_cli("status", "dismiss", "does-not-exist"), 1)


if __name__ == "__main__":
    unittest.main()
