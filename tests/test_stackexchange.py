import time
import unittest

from helpers import make_thread  # noqa: F401  (ensures sys.path setup)
from src.core.models import community_label, responses_label
from src.core.project import load_project
from src.core.scoring import analyze
from src.sources.base import available_sources
from src.sources.stackexchange.parser import parse_question
from src.sources.stackexchange.scanner import StackExchangeScanner

PROJECT = load_project("cycling")


def se_item(title, *, qid=123, answers=1, score=4, body="<p>How do I do this?</p>",
            age_h=3.0):
    return {
        "question_id": qid,
        "title": title,
        "link": f"https://bicycles.stackexchange.com/questions/{qid}/slug",
        "creation_date": int(time.time() - age_h * 3600),
        "score": score,
        "answer_count": answers,
        "body": body,
        "owner": {"display_name": "rider"},
        "tags": ["training"],
    }


class ParserTests(unittest.TestCase):
    def test_parse_question(self):
        t = parse_question(se_item("How do I calculate my FTP?"), "bicycles")
        self.assertEqual(t.source, "stackexchange")
        self.assertEqual(t.source_type, "qa")
        self.assertEqual(t.source_context, "bicycles")
        self.assertEqual(t.stable_id, "bicycles:q123")
        self.assertEqual(t.id, "stackexchange:bicycles:q123")
        self.assertEqual(t.num_comments, 1)          # answer_count
        self.assertEqual(t.score, 4)
        self.assertNotIn("<", t.body)                # HTML stripped

    def test_same_qid_different_sites_distinct(self):
        a = parse_question(se_item("x", qid=5), "bicycles")
        b = parse_question(se_item("x", qid=5), "fitness")
        self.assertNotEqual(a.stable_id, b.stable_id)

    def test_missing_id_skipped(self):
        self.assertIsNone(parse_question({"title": "no id"}, "bicycles"))


class ScoringTests(unittest.TestCase):
    def test_recent_uncrowded_question_scores_high(self):
        t = parse_question(se_item("How do I calculate my FTP from a ramp test?",
                                   answers=0, age_h=2), "bicycles")
        o = analyze(t, PROJECT)
        self.assertEqual(o.intent, "ftp")
        self.assertEqual(o.recommended_action, "worth_replying")
        labels = [b["label"] for b in o.score_breakdown]
        self.assertIn("recent thread", labels)        # SE provides real dates
        self.assertIn("not crowded yet", labels)       # answer_count is known
        self.assertGreaterEqual(o.relevance_score, 4)


class LabelTests(unittest.TestCase):
    def test_community_label(self):
        self.assertEqual(community_label("reddit", "cycling"), "r/cycling")
        self.assertEqual(community_label("stackexchange", "bicycles"), "bicycles SE")

    def test_responses_label(self):
        self.assertEqual(responses_label("stackexchange"), "Answers")
        self.assertEqual(responses_label("reddit"), "Comments")


class ScannerTests(unittest.TestCase):
    class _FakeClient:
        def search(self, site, query, sort="creation", pagesize=20, page=1):
            return {"items": [
                se_item("FTP question", qid=1),
                se_item("Zone 2 question", qid=2),
            ]}

    def _project(self, **se_cfg):
        p = load_project("cycling")
        s = p.config.setdefault("sources", {}).setdefault("stackexchange", {})
        s.update({"enabled": True, "sites": ["bicycles"], **se_cfg})
        return p

    def test_registered(self):
        self.assertIn("stackexchange", available_sources())

    def test_scan_parses_and_dedupes(self):
        threads = StackExchangeScanner(client=self._FakeClient()).scan(self._project())
        self.assertEqual({t.id for t in threads},
                         {"stackexchange:bicycles:q1", "stackexchange:bicycles:q2"})

    def test_disabled_returns_empty(self):
        p = load_project("cycling")
        p.config.setdefault("sources", {}).setdefault("stackexchange", {})["enabled"] = False
        self.assertEqual(StackExchangeScanner(client=self._FakeClient()).scan(p), [])


if __name__ == "__main__":
    unittest.main()
