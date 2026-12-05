import unittest
from unittest.mock import patch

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

    def test_security_interest_suggestions_share_conversational_notice(self):
        short = review_extracted_clause(terms(SHORT_CLAUSE))
        missing = review_extracted_clause(terms("관리비는 매달 납부한다."))
        self.assertEqual(short["suggestion"]["notice"], missing["suggestion"]["notice"])
        self.assertTrue(short["suggestion"]["notice"].startswith("협의용 예시예요."))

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


    def test_standard_form_keeps_first_term_and_ignores_breach_remedy(self):
        sample = terms()
        sample["form"] = "standard_2023"
        sample["section_status"] = {"base_terms": "read", "custom_terms": "empty"}
        sample["base_terms"] = [
            {"no": 1, "text": "임차인은 전입신고와 확정일자를 받기로 하고, 임대인은 위 약정일자의 다음 날까지 저당권 등 담보권을 설정할 수 없다."},
            {"no": 2, "text": "임대인이 위 특약에 위반하여 담보권을 설정한 경우 임차인은 해제 또는 해지할 수 있다."},
            {"no": 3, "text": "선순위 임대차 정보를 확인한다."},
            {"no": 4, "text": "분쟁조정에 동의한다."},
            {"no": 5, "text": "재건축 계획을 확인한다."},
            {"no": 6, "text": "상세주소 부여 신청에 동의한다."},
        ]
        self.assertEqual(review_extracted_clause(sample)["status"], "example_matched")
        sample["section_status"]["custom_terms"] = "read"
        sample["custom_terms"] = [{"text": SHORT_CLAUSE}]
        self.assertEqual(review_extracted_clause(sample)["status"], "review_required")

    def test_missing_security_interest_clause_suggests_an_addition(self):
        empty = terms()
        empty["section_status"]["custom_terms"] = "empty"
        for sample in (empty, terms("관리비는 매달 납부한다.")):
            with self.subTest(sample=sample):
                result = review_extracted_clause(sample)
                self.assertEqual(result["status"], "suggest_example")
                self.assertIn("찾지 못했어요", result["description"])
                self.assertEqual(result["suggestion"]["text"], COVERED_CLAUSE)
                self.assertTrue(result["evidence"])

    def test_tax_certificate_waiver_shows_grounded_suggestion_in_report(self):
        analysis = {
            "analysis_id": "tax-demo",
            "grade": "주의",
            "flags": [],
            "special_terms": terms("임대인은 국세·지방세 납세증명서를 제시하지 않는다."),
        }
        result = enrich_analysis_result(analysis)
        self.assertEqual(result["grade"], "주의")
        review = result["clause_review"]
        self.assertEqual(review["status"], "suggest_example")
        self.assertEqual(review["suggestion"]["label"], "납세증명서 확인 특약 수정 예시")
        self.assertIn("미납국세와 체납액", review["suggestion"]["text"])
        self.assertIn("law:001248:제3조의7", [source["id"] for source in review["evidence"]])

    def test_tax_certificate_waiver_without_source_only_requests_review(self):
        with patch("ai.clause_review.resolve_evidence", return_value=[]):
            result = review_extracted_clause(terms("임대인은 지방세 납세증명서의 제시를 생략한다."))
        self.assertEqual(result["status"], "review_required")
        self.assertIn("납세증명서", result["description"])
        self.assertIsNone(result["suggestion"])
        self.assertEqual(result["evidence"], [])

    def test_tax_certificate_disclosure_or_inspection_consent_is_not_flagged(self):
        for text in (
            "임대인은 국세·지방세 납세증명서를 제시한다.",
            "임대인은 계약 전에 미납국세와 미납지방세 열람에 각각 동의한다.",
            "납세증명서 제시를 생략하지 않는다.",
            "납세증명서 제시를 생략할 수 없다.",
        ):
            with self.subTest(text=text):
                result = review_extracted_clause(terms(COVERED_CLAUSE, text))
                self.assertEqual(result["status"], "example_matched")
                self.assertIsNone(result["suggestion"])

    def test_reviewed_tax_certificate_waiver_variants(self):
        for text in (
            "납세증명서 제시를 생략한다.",
            "임대인은 납세증명서를 제시하지 아니한다.",
            "임대인은 납세증명서의 제시를 생략하기로 한다.",
            "납세증명서 제시는 생략한다.",
        ):
            with self.subTest(text=text):
                report = review_extracted_clause(terms(COVERED_CLAUSE, text))
                self.assertEqual(report["suggestion"]["label"], "납세증명서 확인 특약 수정 예시")

    def test_standard_tax_clause_is_optional_and_cannot_replace_the_law(self):
        text = "납세증명서 제시를 생략한다."
        law = {"id": "law:001248:제3조의7"}
        template = {"id": "template:moj:lease-2023-3"}
        for optional in ([], [template]):
            with self.subTest(optional=optional), patch(
                "ai.clause_review.resolve_evidence", side_effect=[[law], optional],
            ):
                report = review_extracted_clause(terms(text))
                self.assertEqual(report["evidence"], [law, *optional])
                self.assertEqual(report["status"], "suggest_example")
