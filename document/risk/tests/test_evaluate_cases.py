"""Regression coverage for the committed synthetic risk evaluation."""
import json
import unittest

from document.risk.evaluate_cases import CASE_FILE, evaluate


class RiskEvaluationTests(unittest.TestCase):
    def test_all_synthetic_scenarios_match_their_labels(self):
        cases = json.loads(CASE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 30)

        report = evaluate(cases)
        for result in report["results"]:
            with self.subTest(case=result["id"]):
                self.assertEqual(result["grade"], result["expected_grade"])
                self.assertEqual(result["unexpected_flags"], [])
                self.assertEqual(result["missing_flags"], [])

        self.assertEqual(report["grade_matches"], 30)
        self.assertEqual(report["true_positive"], 22)
        self.assertEqual(report["false_positive"], 0)
        self.assertEqual(report["false_negative"], 0)
