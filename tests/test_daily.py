import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import src.cli as climod
from helpers import make_thread
from src.core.project import load_project
from src.core.scoring import analyze
from src.core.store import ReviewStore


def _opp(title, sub, tid):
    project = load_project("cycling")
    t = make_thread(title, subreddit=sub)
    t.id, t.stable_id = f"reddit:{tid}", tid
    return analyze(t, project)


class _FakeSource:
    """Stands in for the Reddit adapter so `daily` runs without the network."""
    name = "reddit"
    source_type = "forum"

    def __init__(self, threads=()):
        self._threads = list(threads)

    def scan(self, project):
        return self._threads


class DailyCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "daily.db")
        # Seed two new opportunities: one link-worthy (Zwift), one not (cycling).
        with ReviewStore(self.db) as s:
            s.upsert_scan([
                _opp("How do I calculate my FTP from a ramp test?", "Zwift", "t3_z"),
                _opp("How do I calculate my FTP?", "cycling", "t3_c"),
            ])
        self._orig = climod.get_source
        climod.get_source = lambda name: _FakeSource()

    def tearDown(self):
        climod.get_source = self._orig
        self.tmp.cleanup()

    def run_daily(self, *extra):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = climod.main(["--db", self.db, "daily", "--project", "cycling", *extra])
        return rc, buf.getvalue()

    def test_daily_runs_and_prints_summary(self):
        rc, out = self.run_daily()
        self.assertEqual(rc, 0)
        self.assertIn("streamlit run app.py", out)
        self.assertIn("new threads", out)
        self.assertIn("resurfaced threads", out)
        self.assertIn("high relevance", out)
        self.assertIn("worth replying", out)
        self.assertIn(self.db, out)  # current DB path printed

    def test_daily_writes_digest(self):
        rc, out = self.run_daily()
        self.assertEqual(rc, 0)
        self.assertIn("Markdown digest", out)
        self.assertTrue(any("cycling-" in line and line.strip().endswith(".md")
                            for line in out.splitlines()))

    def test_daily_counts_worth_replying(self):
        # Both seeded threads are specific FTP questions -> worth replying.
        _, out = self.run_daily("--min-score", "-99")
        line = next(l for l in out.splitlines() if "worth replying" in l)
        self.assertTrue(line.strip().endswith("2"), line)

    def test_daily_marks_new_seen(self):
        self.run_daily()
        with ReviewStore(self.db) as s:
            self.assertEqual(s.get("reddit:t3_z")["status"], "seen")


class SampleModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "sample.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_sample_threads(self):
        project = load_project("cycling")
        threads = climod.load_sample_threads(project)
        self.assertGreater(len(threads), 5)
        self.assertTrue(all(t.source == "reddit" and t.stable_id for t in threads))

    def test_daily_sample_runs_without_network(self):
        # No source stub here: --sample must not touch get_source/network at all.
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = climod.main(["--db", self.db, "daily", "--project", "cycling",
                              "--sample"])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("new threads", out)
        with ReviewStore(self.db) as s:
            self.assertGreater(len(s.list("cycling")), 5)


if __name__ == "__main__":
    unittest.main()
