import tempfile
import unittest
from pathlib import Path

from helpers import make_thread
from src.cli import main
from src.core.project import load_project
from src.core.scoring import analyze
from src.core.store import ReviewStore


def _opp(title, sub="Zwift", tid=None, comments=3):
    project = load_project("cycling")
    t = make_thread(title, subreddit=sub, num_comments=comments)
    if tid:
        t.id, t.stable_id = f"reddit:{tid}", tid
    return analyze(t, project)


class FeedbackPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "fb.db"

    def tearDown(self):
        self.tmp.cleanup()

    def store(self):
        return ReviewStore(self.db)

    def test_feedback_fields_persist(self):
        s = self.store()
        s.upsert_scan([_opp("How do I calculate my FTP?", tid="t3_fb")])
        s.set_feedback(
            "reddit:t3_fb",
            decision="useful",
            action_taken="replied",
            comment_url="https://reddit.com/r/Zwift/comments/x/y/",
        )
        s.close()

        s2 = self.store()  # separate connection == separate run
        row = s2.get("reddit:t3_fb")
        self.assertEqual(row["decision"], "useful")
        self.assertEqual(row["action_taken"], "replied")
        self.assertTrue(row["comment_url"])
        self.assertIsNotNone(row["feedback_at"])
        s2.close()

    def test_reason_not_useful_persists(self):
        s = self.store()
        s.upsert_scan([_opp("Zone 2 help?", tid="t3_nu")])
        s.set_feedback("reddit:t3_nu", decision="not_useful",
                       reason_not_useful="OP already had a great answer")
        row = s.get("reddit:t3_nu")
        self.assertEqual(row["decision"], "not_useful")
        self.assertEqual(row["reason_not_useful"], "OP already had a great answer")
        s.close()

    def test_feedback_auto_reviews_open_items(self):
        s = self.store()
        s.upsert_scan([_opp("How do I calculate my FTP?", tid="t3_auto")])
        self.assertEqual(s.get("reddit:t3_auto")["status"], "new")
        s.set_feedback("reddit:t3_auto", decision="maybe")
        self.assertEqual(s.get("reddit:t3_auto")["status"], "reviewed")
        s.close()

    def test_feedback_does_not_override_acted(self):
        s = self.store()
        s.upsert_scan([_opp("How do I calculate my FTP?", tid="t3_act")])
        s.set_status("reddit:t3_act", "acted")
        s.set_feedback("reddit:t3_act", decision="useful")
        self.assertEqual(s.get("reddit:t3_act")["status"], "acted")
        s.close()

    def test_invalid_values_rejected(self):
        s = self.store()
        s.upsert_scan([_opp("FTP?", tid="t3_bad")])
        with self.assertRaises(ValueError):
            s.set_feedback("reddit:t3_bad", decision="great")
        with self.assertRaises(ValueError):
            s.set_feedback("reddit:t3_bad", action_taken="posted_spam")
        s.close()

    def test_empty_feedback_is_noop(self):
        s = self.store()
        s.upsert_scan([_opp("FTP?", tid="t3_empty")])
        self.assertFalse(s.set_feedback("reddit:t3_empty"))
        s.close()

    def test_reset_clears_feedback(self):
        s = self.store()
        s.upsert_scan([_opp("FTP?", tid="t3_rst")])
        s.set_feedback("reddit:t3_rst", decision="useful", action_taken="saved_for_later")
        s.reset("reddit:t3_rst")
        row = s.get("reddit:t3_rst")
        self.assertIsNone(row["decision"])
        self.assertIsNone(row["action_taken"])
        self.assertIsNone(row["feedback_at"])
        s.close()


class FeedbackFilteringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "fbfilter.db"
        s = ReviewStore(self.db)
        s.upsert_scan([
            _opp("How do I calculate my FTP?", sub="Zwift", tid="t3_u1"),
            _opp("TrainerRoad vs Zwift?", sub="Zwift", tid="t3_u2"),
            _opp("Zone 2 help?", sub="cycling", tid="t3_n1"),
        ])
        s.set_feedback("reddit:t3_u1", decision="useful", action_taken="replied")
        s.set_feedback("reddit:t3_u2", decision="useful", action_taken="no_comment")
        s.set_feedback("reddit:t3_n1", decision="not_useful", action_taken="ignored")
        s.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_filter_by_decision(self):
        s = ReviewStore(self.db)
        useful = s.list("cycling", decision="useful")
        self.assertEqual({r["opportunity_id"] for r in useful},
                         {"reddit:t3_u1", "reddit:t3_u2"})
        not_useful = s.list("cycling", decision="not_useful")
        self.assertEqual([r["opportunity_id"] for r in not_useful], ["reddit:t3_n1"])
        s.close()

    def test_filter_by_action_taken(self):
        s = ReviewStore(self.db)
        replied = s.list("cycling", action_taken="replied")
        self.assertEqual([r["opportunity_id"] for r in replied], ["reddit:t3_u1"])
        s.close()

    def test_aggregates_by_subreddit_and_topic(self):
        s = ReviewStore(self.db)
        summary = s.feedback_summary("cycling")
        by_sub = {r["key"]: r for r in summary["by_subreddit"]}
        self.assertEqual(by_sub["Zwift"]["useful"], 2)
        self.assertEqual(by_sub["Zwift"]["replied"], 1)
        self.assertEqual(by_sub["cycling"]["not_useful"], 1)
        topics = {r["key"] for r in summary["by_intent"] if r["reviewed"] > 0}
        self.assertIn("ftp", topics)
        # Page aggregates no longer exist.
        self.assertNotIn("recommended_pages", summary)
        self.assertNotIn("linked_pages", summary)
        s.close()


class FeedbackCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "fbcli.db")
        s = ReviewStore(self.db)
        s.upsert_scan([_opp("How do I calculate my FTP?", tid="t3_cli")])
        s.close()

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *argv):
        return main(["--db", self.db, *argv])

    def test_cli_feedback_persists(self):
        rc = self.cli("status", "feedback", "t3_cli", "--decision", "useful",
                      "--action", "replied", "--comment-url", "https://reddit.com/x")
        self.assertEqual(rc, 0)
        with ReviewStore(self.db) as s:
            row = s.get("reddit:t3_cli")
        self.assertEqual(row["decision"], "useful")
        self.assertEqual(row["action_taken"], "replied")
        self.assertEqual(row["comment_url"], "https://reddit.com/x")

    def test_cli_stats_runs(self):
        self.cli("status", "feedback", "t3_cli", "--decision", "useful")
        self.assertEqual(self.cli("status", "stats", "--project", "cycling"), 0)

    def test_cli_list_filter_by_decision(self):
        self.cli("status", "feedback", "t3_cli", "--decision", "not_useful")
        self.assertEqual(
            self.cli("status", "list", "--project", "cycling",
                     "--decision", "not_useful"), 0)


if __name__ == "__main__":
    unittest.main()
