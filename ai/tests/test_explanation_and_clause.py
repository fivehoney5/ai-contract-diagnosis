import unittest

from ai.demo_clause_review import review_demo_clause
from ai.report_cards import enrich_analysis_result


class ExplanationTests(unittest.TestCase):
    def setUp(self):
        self.analysis = {
            "analysis_id": "sample",
            "grade": "위험",
            "special_terms": {"section_text": "PRIVATE_TEST_MARKER"},
            "flags": [{"code": "TRUST_REGISTERED", "level": "위험"}],
        }

    def test_selector_receives_only_public_candidates(self):
        def choose(payload):
            self.assertEqual(set(payload), {"signal", "instruction", "candidates"})
            self.assertNotIn("PRIVATE_TEST_MARKER", str(payload))
            self.assertEqual(payload["signal"], "TRUST_REGISTERED")
            self.assertTrue(all(set(item) == {"id", "title", "summary"} for item in payload["candidates"]))
            selected.append(payload["candidates"][-1]["summary"])
            return payload["candidates"][-1]["id"]

        selected = []
        result = enrich_analysis_result(self.analysis, select_explanation=choose)
        self.assertEqual(len(selected), 1)
        card = result["report_cards"][0]
        self.assertIn(selected[0], card["description"])
        self.assertEqual(card["evidence"][0]["summary"], selected[0])
        self.assertEqual(result["grade"], self.analysis["grade"])

    def test_provider_failure_and_unrecognized_output_fall_back(self):
        def unavailable(_):
            raise TimeoutError()

        expected = enrich_analysis_result(self.analysis)
        for callback in (unavailable, lambda _: "invented text", lambda _: {"id": "unknown"}):
            with self.subTest(callback=callback):
                self.assertEqual(enrich_analysis_result(self.analysis, select_explanation=callback), expected)


class DemoClauseTests(unittest.TestCase):
    def test_only_shortened_clause_has_grounded_suggestion(self):
        result = review_demo_clause("balance_only")
        self.assertEqual(result["suggestion"]["label"], "검토용 예시 문구")
        self.assertIn("약정일의 다음 날", result["suggestion"]["text"])
        self.assertIn("법률 자문", result["suggestion"]["notice"])
        self.assertIn("기본특약 ①", result["evidence"][0]["summary"])
        self.assertTrue(result["evidence"][0]["url"].endswith("/452786/download.do#page=2"))

    def test_unreadable_and_covered_do_not_offer_rewrite(self):
        for scenario in ("unreadable", "covered"):
            result = review_demo_clause(scenario)
            self.assertIsNone(result["suggestion"])
            self.assertEqual(result["evidence"], [])
