import unittest
from unittest.mock import Mock, patch

from ai.clause_review import COVERED_CLAUSE, SHORT_CLAUSE, review_extracted_clauses
from ai.report_cards import enrich_analysis_result
from ai.runtime_retrieval import make_retriever

DELAY = "보증금은 계약 종료 시 반환하되 임대인은 반환을 최대 6개월까지 유예할 수 있다."
MORTGAGE = "현재 설정된 근저당권(채권최고액 금 360,000,000원)은 잔금 지급 후에도 그대로 유지하며, 임대인은 이를 말소하거나 감액할 의무를 지지 아니한다."
TRUST = "현재 설정된 신탁등기(수탁자 가상신탁주식회사)는 잔금 지급 후에도 그대로 유지하며, 임대인은 이를 말소하거나 이전할 의무를지지 아니한다."
WAIVER = "임차인은 전세보증금반환보증 가입을 위한 서류 제공 등 협조를 임대인에게 요구하지 않기로 한다."


def terms(*texts):
    return {
        "extraction_status": "ok",
        "section_status": {"base_terms": "read", "custom_terms": "read"},
        "base_terms": [{"text": COVERED_CLAUSE}],
        "custom_terms": [{"text": text} for text in texts],
    }


class MultipleReviews(unittest.TestCase):
    def test_report_preserves_first_and_deduplicates_each_type(self):
        for clause, source in ((TRUST, "guide:hug:trust-consent"), (MORTGAGE, "incident:hug:unfulfilled-release")):
            compose = Mock()
            result = enrich_analysis_result({
                "analysis_id": "demo", "grade": "주의", "flags": [],
                "special_terms": terms(clause, DELAY, WAIVER, WAIVER),
            }, retrieve=make_retriever(), compose=compose)
            reviews = result["clause_reviews"]
            self.assertEqual(result["grade"], "주의")
            self.assertEqual(result["clause_review"], reviews[0])
            self.assertEqual(len(reviews), 3)
            self.assertIn("반환", reviews[0]["suggestion"]["label"])
            self.assertEqual(reviews[1]["evidence"][0]["id"], source)
            self.assertEqual(reviews[2]["evidence"][0]["id"], "guide:hug:guarantee-documents")
            compose.assert_not_called()

    def test_positive_conditional_and_negated_terms(self):
        for text in (
            "임대인이 잔금 전까지 근저당권을 말소하지 않는다면 계약은 해제되고 보증금을 즉시 반환한다.",
            "임대인이 보증보험 가입에 협조하지 않는다면 임차인은 계약을 해제할 수 있다.",
            "임대인은 근저당권을 말소할 의무가 없다는 주장을 할 수 없다.",
            "임대인이 신탁등기를 잔금 후에도 유지한다면 계약을 해제할 수 있다.",
            "잔금 후에도 근저당권을 유지한다고 주장할 수 없다.",
            "임대인은 근저당권을 말소하지 않는다고 할 수 없다.",
            "임대인은 보증보험 가입에 협조할 의무가 없다는 주장을 하지 않는다.",
            "임대인은 근저당권을 잔금일까지 말소한다.",
            "근저당을 말소하지 않으면 계약을 해제한다.",
            "임대인은 전세보증보험 가입에 협조한다.",
            "임대인은 전세보증보험 가입에 협조하지 않을 수 없다.",
            "보증보험 가입에 협조하지 않는 경우 계약을 해제한다.",
            "신탁등기는 잔금 전에 정리한다.",
            "임차인은 반려동물을 키우지 않는다.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(review_extracted_clauses(terms(text))[0]["suggestion"])

    def test_explicit_refusal_with_time_before_right(self):
        for text, label in (
            ("잔금 후에도 근저당권을 유지한다.", "근저당"),
            ("잔금 지급 이후에도 신탁등기를 그대로 유지한다.", "신탁"),
            ("임대인은 근저당권을 말소할 의무가 없다.", "근저당"),
            ("임대인은 보증보험 가입에 협조하지 않는다.", "반환보증"),
        ):
            with self.subTest(text=text):
                review, = review_extracted_clauses(terms(text))
                self.assertIn(label, review["suggestion"]["label"])

    def test_low_confidence_blocks_all(self):
        sample = dict(terms(DELAY, MORTGAGE, WAIVER), warnings=["LOW_OCR_CONFIDENCE"])
        self.assertEqual([r["status"] for r in review_extracted_clauses(sample)], ["unreadable"])

    def test_missing_evidence_never_invents_terms(self):
        with patch("ai.clause_review.resolve_evidence", return_value=[]):
            reviews = review_extracted_clauses(terms(MORTGAGE, WAIVER, TRUST, DELAY))
            self.assertEqual([r["status"] for r in reviews], ["review_required"] * 4)

    def test_explicit_short_restriction_is_not_lost(self):
        sample = terms(WAIVER, SHORT_CLAUSE)
        sample["section_status"]["base_terms"] = "empty"
        self.assertEqual(len(review_extracted_clauses(sample)), 2)

    def test_examples_keep_source_and_conditions(self):
        checks = [
            (DELAY, "qna:2478", ("인도하는 것과 동시에", "조건으로 삼지 않는다")),
            ("임대인은 국세 납세증명서를 제시하지 않는다.", "law:001248:제3조의7",
             ("계약 체결 전에", "열람", "각각 동의")),
            (MORTGAGE, "incident:hug:unfulfilled-release", ("말소 기한", "등기부")),
            (TRUST, "guide:hug:trust-consent", ("임대 권한", "동의 여부")),
            (WAIVER, "guide:hug:guarantee-documents", ("서류 제공", "보증기관에 별도로 확인")),
        ]
        for phrase, source, conditions in checks:
            with self.subTest(phrase=phrase):
                review = review_extracted_clauses(terms(phrase))[0]
                self.assertIn(source, [entry["id"] for entry in review["evidence"]])
                self.assertIn("협의용", review["suggestion"]["notice"])
                for condition in conditions:
                    self.assertIn(condition, review["suggestion"]["text"])
                self.assertNotRegex(review["suggestion"]["text"], "무조건|100%|가입이 보장")

    def test_return_requires_more_than_moving_advice(self):
        from ai.corpus_search import search_public_corpus

        def only_moving_advice(query, *, source_type, limit):
            return [r for r in search_public_corpus(query, source_type=source_type, limit=limit)
                    if r.id == "qna:2464"]

        review = review_extracted_clauses(terms(DELAY), retrieve=only_moving_advice)[0]
        self.assertIn("qna:2478", [e["id"] for e in review["evidence"]])
