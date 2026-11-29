import unittest

from ai.clause_review import COVERED_CLAUSE, SHORT_CLAUSE, review_extracted_clause
from ai.report_cards import enrich_analysis_result


def terms(*texts, base=()):
    return {
        "extraction_status": "ok",
        "section_status": {"base_terms": "read" if base else "empty", "custom_terms": "read"},
        "base_terms": [{"text": text} for text in base],
        "custom_terms": [{"text": text} for text in texts],
        "external_send_allowed": False,
    }


class ExtractedClauseTests(unittest.TestCase):
    def test_known_short_clause_returns_grounded_example(self):
        report = review_extracted_clause(terms(SHORT_CLAUSE + "\n"))
        self.assertEqual(report["status"], "suggest_example")
        self.assertTrue(report["evidence"][0]["url"].endswith("#page=2"))

    def test_unreadable_and_low_confidence_do_not_make_suggestions(self):
        for sample in (None, {**terms(SHORT_CLAUSE), "warnings": ["LOW_OCR_CONFIDENCE"]}):
            result = review_extracted_clause(sample)
            self.assertEqual(result["status"], "unreadable")
            self.assertIsNone(result["suggestion"])

    def test_conflicting_unrecognized_and_missing_text_require_review(self):
        for sample in (
            terms(SHORT_CLAUSE, base=[COVERED_CLAUSE]),
            terms(SHORT_CLAUSE + " 단, 임대인이 요청하면 예외로 한다."),
            terms(),
            terms("관리비는 매달 납부한다."),
        ):
            result = review_extracted_clause(sample)
            self.assertEqual(result["status"], "review_required")
            self.assertIsNone(result["suggestion"])

    def test_known_covered_clause_and_untouched_input(self):
        sample = terms(COVERED_CLAUSE, "관리비는 매달 납부한다.")
        result = review_extracted_clause(sample)
        self.assertEqual(result["status"], "example_matched")
        self.assertIsNone(result["suggestion"])
        self.assertEqual(sample["custom_terms"][0]["text"], COVERED_CLAUSE)


    def test_report_enrichment_is_additive(self):
        analysis = {"analysis_id": "demo", "grade": "주의", "flags": [], "special_terms": terms(SHORT_CLAUSE)}
        result = enrich_analysis_result(analysis)
        self.assertEqual(result["grade"], "주의")
        self.assertEqual(result["flags"], [])
        self.assertEqual(result["clause_review"]["status"], "suggest_example")
        self.assertNotIn("clause_review", analysis)
        self.assertNotIn("clause_review", enrich_analysis_result({**analysis, "special_terms": None}))

    def test_related_note_requires_review(self):
        sample = terms(SHORT_CLAUSE)
        sample["custom_terms"][0]["note"] = "단, 담보권 설정 예외가 있다."
        self.assertEqual(review_extracted_clause(sample)["status"], "review_required")
