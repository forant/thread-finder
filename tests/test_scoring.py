import unittest

from helpers import make_thread
from src.core.project import load_project
from src.core.scoring import analyze, looks_like_question


class ScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = load_project("cycling")

    def analyze(self, thread):
        return analyze(thread, self.project)

    def test_specific_question_is_worth_replying(self):
        t = make_thread("How do I calculate my FTP from a ramp test?",
                        subreddit="Zwift", num_comments=2, age_hours=3)
        o = self.analyze(t)
        self.assertEqual(o.intent, "ftp")
        self.assertEqual(o.recommended_action, "worth_replying")
        self.assertGreaterEqual(o.relevance_score, 4)
        # No page-mapping / link fields exist anymore.
        self.assertFalse(hasattr(o, "recommended_page"))
        self.assertFalse(hasattr(o, "link_recommended"))

    def test_crowded_thread_penalized(self):
        t = make_thread("How do I calculate my FTP?",
                        subreddit="Zwift", num_comments=80, age_hours=5)
        o = self.analyze(t)
        labels = [b["label"] for b in o.score_breakdown]
        self.assertIn("already crowded", labels)

    def test_noise_is_skipped(self):
        t = make_thread("New bike day! Rate my setup 🚲", subreddit="cycling")
        o = self.analyze(t)
        self.assertEqual(o.recommended_action, "skip")
        self.assertLess(o.score, 1.0)

    def test_on_topic_non_question_is_read_for_context(self):
        t = make_thread("Took a recovery ride today, legs felt great after a rest day",
                        subreddit="Zwift", num_comments=1, age_hours=4)
        o = self.analyze(t)
        self.assertEqual(o.intent, "recovery")
        self.assertEqual(o.recommended_action, "read_for_context")

    def test_off_topic_is_skipped(self):
        t = make_thread("What handlebar tape do you all like?", subreddit="cycling",
                        num_comments=2, age_hours=2)
        o = self.analyze(t)
        self.assertEqual(o.intent, "generic_training")
        self.assertEqual(o.recommended_action, "skip")

    def test_recent_and_uncrowded_bonus(self):
        recent = self.analyze(make_thread("How do I calculate FTP?", subreddit="Zwift",
                                          num_comments=2, age_hours=1))
        old = self.analyze(make_thread("How do I calculate FTP?", subreddit="Zwift",
                                       num_comments=2, age_hours=200))
        self.assertGreater(recent.score, old.score)

    def test_relevance_band_in_range(self):
        o = self.analyze(make_thread("How do I calculate FTP?", subreddit="Zwift"))
        self.assertTrue(1 <= o.relevance_score <= 5)

    def test_question_detection(self):
        self.assertTrue(looks_like_question(make_thread("Is my W/kg good?")))
        self.assertFalse(looks_like_question(make_thread("Rode 100km today.")))


if __name__ == "__main__":
    unittest.main()
