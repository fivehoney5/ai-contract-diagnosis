import unittest

from ai.evaluate_retrieval import measure


class RetrievalEvaluationTests(unittest.TestCase):
    def test_hits_misses_partial_recall_and_duplicate_candidates(self):
        cases = [
            {"id": "hit", "source_type": "law", "query": "one", "expected_ids": ["a", "b"]},
            {"id": "miss", "source_type": "law", "query": "two", "expected_ids": ["b"]},
        ]
        retrieved = {"one": ["wrong", "wrong", "a"], "two": ["wrong", "other", "b"]}
        report = measure(cases, lambda _, query, limit: retrieved[query], limit=2)
        self.assertEqual(report["hit_rate"], 0.5)
        self.assertEqual(report["mean_reciprocal_rank"], 0.25)
        self.assertEqual(report["mean_recall"], 0.25)
        self.assertEqual([item["first_relevant_rank"] for item in report["results"]], [2, None])

    def test_missing_labels_are_rejected(self):
        case = {"id": "bad", "source_type": "law", "query": "one", "expected_ids": []}
        with self.assertRaisesRegex(ValueError, "no expected"):
            measure([case], lambda *_: [], limit=2)
