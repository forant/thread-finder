import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from helpers import make_thread
from src.core.project import load_project
from src.core.scoring import analyze
from src.core.store import ReviewStore, include_in_digest


def _opp(title, sub="Zwift", comments=3, age_h=2, tid=None):
    project = load_project("cycling")
    t = make_thread(title, subreddit=sub, num_comments=comments, age_hours=age_h)
    if tid:
        t.id = f"reddit:{tid}"
        t.stable_id = tid
    return analyze(t, project)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "test.db"

    def tearDown(self):
        self.tmp.cleanup()

    def store(self):
        return ReviewStore(self.db)

    # 1) De-duplication across scans -----------------------------------------
    def test_dedupe_across_scans(self):
        opp = _opp("How do I calculate my FTP?", tid="t3_dedupe")
        s = self.store()
        out1 = s.upsert_scan([opp])
        self.assertEqual(out1[0].state, "new")

        # Same thread, second scan -> updates the same row, not a new one.
        out2 = s.upsert_scan([opp])
        self.assertEqual(out2[0].state, "unchanged")
        rows = s.list("cycling")
        self.assertEqual(len(rows), 1)
        s.close()

    def test_highest_score_retained(self):
        s = self.store()
        hi = _opp("How do I calculate my FTP?", sub="Zwift", comments=2, tid="t3_hi")
        s.upsert_scan([hi])  # strong score
        lo = _opp("How do I calculate my FTP?", sub="cycling", comments=2, tid="t3_hi")
        s.upsert_scan([lo])  # weaker score, same id
        row = s.get("reddit:t3_hi")
        self.assertGreaterEqual(row["highest_score"], row["last_score"])
        self.assertGreater(row["highest_score"], 0)
        s.close()

    # 2) Status persistence across "runs" (separate connections) -------------
    def test_status_persists_across_connections(self):
        opp = _opp("How do I calculate my FTP?", tid="t3_persist")
        s1 = self.store()
        s1.upsert_scan([opp])
        s1.set_status("reddit:t3_persist", "reviewed")
        s1.close()

        s2 = self.store()  # fresh connection == fresh "CLI run"
        row = s2.get("reddit:t3_persist")
        self.assertEqual(row["status"], "reviewed")
        s2.close()

    # 3) Dismissed/acted excluded from digest --------------------------------
    def test_dismissed_and_acted_excluded_from_digest(self):
        s = self.store()
        s.upsert_scan([
            _opp("How do I calculate my FTP?", tid="t3_new"),
            _opp("Zone 2 confusion, help?", tid="t3_dismiss"),
            _opp("TrainerRoad vs Zwift?", sub="Zwift", tid="t3_acted"),
        ])
        s.set_status("reddit:t3_dismiss", "dismissed")
        s.set_status("reddit:t3_acted", "acted")
        ids = {o.id for o in s.digest_opportunities("cycling", min_score=-99)}
        self.assertIn("reddit:t3_new", ids)
        self.assertNotIn("reddit:t3_dismiss", ids)
        self.assertNotIn("reddit:t3_acted", ids)
        s.close()

    def test_include_helper(self):
        self.assertTrue(include_in_digest("new", None))
        self.assertTrue(include_in_digest("seen", None))
        self.assertFalse(include_in_digest("dismissed", None))
        self.assertFalse(include_in_digest("acted", None))
        self.assertTrue(include_in_digest("dismissed", "score rose 1→5"))  # resurfaced

    # 4) Resurfacing logic ---------------------------------------------------
    def test_resurfacing_on_material_change(self):
        s = self.store()
        base = _opp("How do I calculate my FTP?", comments=2, tid="t3_resurf")
        s.upsert_scan([base])
        s.set_status("reddit:t3_resurf", "dismissed")

        # Comment count balloons -> material change -> resurfaces.
        busier = _opp("How do I calculate my FTP?", comments=40, tid="t3_resurf")
        out = s.upsert_scan([busier], resurface={"score_delta": 2.0, "comment_delta": 10})
        self.assertEqual(out[0].state, "resurfaced")
        self.assertIn("comments grew", out[0].resurfaced_reason)

        ids = {o.id for o in s.digest_opportunities("cycling", min_score=-99)}
        self.assertIn("reddit:t3_resurf", ids)  # back in the digest
        s.close()

    def test_no_resurface_on_trivial_change(self):
        s = self.store()
        base = _opp("How do I calculate my FTP?", comments=2, tid="t3_trivial")
        s.upsert_scan([base])
        s.set_status("reddit:t3_trivial", "dismissed")
        again = _opp("How do I calculate my FTP?", comments=3, tid="t3_trivial")
        out = s.upsert_scan([again])
        self.assertNotEqual(out[0].state, "resurfaced")
        ids = {o.id for o in s.digest_opportunities("cycling", min_score=-99)}
        self.assertNotIn("reddit:t3_trivial", ids)
        s.close()

    # 5) Note + outcome persistence ------------------------------------------
    def test_note_and_outcome_persist(self):
        s = self.store()
        s.upsert_scan([_opp("How do I calculate my FTP?", tid="t3_note")])
        s.add_note("reddit:t3_note", "DM'd a helpful answer, no link")
        s.set_status("reddit:t3_note", "acted", outcome="posted zone explainer")
        row = s.get("reddit:t3_note")
        self.assertEqual(row["notes"], "DM'd a helpful answer, no link")
        self.assertEqual(row["outcome"], "posted zone explainer")
        self.assertEqual(row["status"], "acted")
        self.assertIsNotNone(row["acted_at"])
        s.close()

    def test_reset_clears_state(self):
        s = self.store()
        s.upsert_scan([_opp("How do I calculate my FTP?", tid="t3_reset")])
        s.set_status("reddit:t3_reset", "dismissed")
        s.reset("reddit:t3_reset")
        row = s.get("reddit:t3_reset")
        self.assertEqual(row["status"], "new")
        self.assertIsNone(row["dismissed_at"])
        s.close()

    # mark_seen transition ---------------------------------------------------
    def test_mark_seen_transitions_new_only(self):
        s = self.store()
        s.upsert_scan([
            _opp("How do I calculate my FTP?", tid="t3_a"),
            _opp("Zone 2 help?", tid="t3_b"),
        ])
        s.set_status("reddit:t3_b", "reviewed")
        s.mark_seen(["reddit:t3_a", "reddit:t3_b"])
        self.assertEqual(s.get("reddit:t3_a")["status"], "seen")
        self.assertEqual(s.get("reddit:t3_b")["status"], "reviewed")  # unchanged
        s.close()


if __name__ == "__main__":
    unittest.main()
