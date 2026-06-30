import unittest

from helpers import make_thread
from src.projects.cycling import intent_rules


class IntentClassificationTests(unittest.TestCase):
    def classify(self, title, body=""):
        return intent_rules.classify(make_thread(title, body=body)).intent

    def test_ftp_question(self):
        self.assertEqual(self.classify("How do I calculate my FTP from a ramp test?"), "ftp")

    def test_ftp_benchmark_beats_plain_ftp(self):
        self.assertEqual(self.classify("Is my FTP good for my age? Average FTP?"), "ftp_benchmarks")

    def test_wkg(self):
        self.assertEqual(self.classify("What's a solid W/kg for racing?"), "wkg")

    def test_improve_wkg_beats_wkg(self):
        self.assertEqual(
            self.classify("How do I improve W/kg and increase W/kg for climbing?"),
            "improve_wkg",
        )

    def test_tr_vs_zwift_beats_alternative(self):
        self.assertEqual(
            self.classify("TrainerRoad vs Zwift — which should I get?"),
            "trainerroad_vs_zwift",
        )

    def test_trainerroad_alternative(self):
        self.assertEqual(
            self.classify("Looking for a cheaper alternative to TrainerRoad"),
            "trainerroad_alternative",
        )

    def test_zone_2(self):
        self.assertEqual(self.classify("Confused about zone 2 training"), "cycling_zones")

    def test_adaptive(self):
        self.assertEqual(
            self.classify("Want a training plan that adapts — current one is too rigid"),
            "adaptive_training",
        )

    def test_recovery(self):
        self.assertEqual(self.classify("Do I need a recovery week? Feeling burnt out"), "recovery")

    def test_smart_trainer(self):
        self.assertEqual(self.classify("Best ERG mode workout for my Wahoo Kickr?"), "smart_trainer")

    def test_generic_fallback(self):
        self.assertEqual(self.classify("What handlebar tape do you all like?"), "generic_training")

    def test_matched_keywords_reported(self):
        m = intent_rules.classify(make_thread("How do I calculate FTP?"))
        self.assertIn("calculate ftp", m.matched_keywords)


if __name__ == "__main__":
    unittest.main()
