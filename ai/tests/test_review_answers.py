import unittest

from ai.review_answers import prepare, summarize


def sample():
    return prepare({"results": [
        {"id": str(i), "expected_ids": ["source"], "retrieved_ids": ["source"],
         "llm_only": {"status": "ok" if i < 2 else "failed"},
         "rag": {"status": "ok", "cited_ids": ["source" if i < 2 else "other"]}}
        for i in range(3)
    ]})


class AnswerReview(unittest.TestCase):
    def test_pending_and_failed_are_not_correct_answers(self):
        scores = summarize(sample())
        self.assertEqual(scores["paired_success"], 2)
        self.assertEqual(scores["pending_pairs"], 2)
        self.assertEqual(scores["expected_in_context"]["count"], 2)
        self.assertEqual(scores["outside_context"]["count"], 1)
        self.assertIsNone(scores["rag"]["direct"]["rate"])
        self.assertIsNone(scores["unsupported_at_most_half"])

    def test_same_denominator_and_zero_baseline(self):
        report = sample()
        for row in report["results"][:2]:
            row["llm_only"]["review"].update(direct=True, unsupported=True)
            row["rag"]["review"].update(direct=False, unsupported=False, citation_support=True)
        scores = summarize(report)
        self.assertTrue(scores["unsupported_at_most_half"])
        self.assertEqual(scores["citation_support"]["rate"], 1)
        self.assertEqual(scores["rag"]["direct"]["rate"], 0)
        for row in report["results"][:2]:
            row["llm_only"]["review"]["unsupported"] = False
        self.assertIsNone(summarize(report)["unsupported_at_most_half"])

    def test_reject_inconsistent_review(self):
        report = sample()
        report["results"][2]["rag"]["review"]["citation_support"] = True
        with self.assertRaises(ValueError):
            summarize(report)
        report = sample()
        report["results"][0]["rag"]["review"]["direct"] = "false"
        with self.assertRaises(ValueError):
            summarize(report)
