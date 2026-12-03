import unittest
from unittest.mock import patch

from ai.report_cards import enrich_analysis_result


def analysis(*terms):
    return {
        "analysis_id": "synthetic",
        "grade": "판단보류",
        "flags": [{"code": "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED", "level": "확인필요"}],
        "special_terms": {
            "extraction_status": "ok",
            "section_status": {"base_terms": "empty", "custom_terms": "read"},
            "custom_terms": [{"text": term} for term in terms],
        },
    }


class PublicEvidenceTests(unittest.TestCase):
    def test_different_sources_are_attached_to_the_right_sections(self):
        for clause in (
            "보증금은 새 임차인이 들어온 뒤에 돌려주며, 반환을 최대 6개월까지 미룰 수 있다.",
            "임대인은 계약 종료 후 다음 임차인과 계약이 체결되는 때에 보증금을 반환한다.",
            "보증금 반환은 임대인의 사정에 따라 계약 종료일로부터 3개월 이내에 할 수 있다.",
        ):
            with self.subTest(clause=clause):
                original = analysis(clause)
                result = enrich_analysis_result(original)
                self.assertEqual(result["grade"], original["grade"])
                self.assertEqual(result["flags"], original["flags"])
                card, = result["report_cards"]
                self.assertTrue(any("표제부가 나온 쪽" in action for action in card["actions"]))
                self.assertTrue(any(
                    "「다른 세대의 선순위 보증금 합계」" in action and "다시 분석" in action
                    for action in card["actions"]
                ))
                self.assertEqual(
                    [item["id"] for item in card["evidence"]],
                    ["law:001248:제3조의6", "law:004950:제6조"],
                )
                review = result["clause_review"]
                self.assertEqual(review["status"], "suggest_example")
                self.assertIn("주택을 인도하는 것과 동시에", review["suggestion"]["text"])
                self.assertIn("반환의 조건으로 삼지 않는다", review["suggestion"]["text"])
                self.assertEqual(
                    [item["id"] for item in review["evidence"]], ["qna:2464", "qna:2478"],
                )
                for item in card["evidence"] + review["evidence"]:
                    self.assertTrue(item["url"].startswith("https://"))
                    self.assertEqual(item["text_type"], "paraphrase")

    def test_ordinary_or_explicitly_undelayed_return_has_no_deferral_evidence(self):
        for clause in (
            "임대인은 계약 종료일에 보증금을 반환한다.",
            "보증금은 새 임차인 입주와 관계없이 반환한다.",
            "보증금 반환을 미룰 수 없다.",
        ):
            with self.subTest(clause=clause):
                review = enrich_analysis_result(analysis(clause))["clause_review"]
                self.assertTrue(all(not item["id"].startswith("qna:") for item in review["evidence"]))
                self.assertEqual(review["suggestion"]["label"], "담보권 설정 제한 추가 예시")

    def test_missing_sources_leave_guidance_without_citations(self):
        with patch("ai.public_evidence._load_records", return_value={}):
            result = enrich_analysis_result(analysis("보증금은 새 세입자가 들어온 뒤에 돌려준다."))
        card, = result["report_cards"]
        self.assertEqual(card["evidence"], [])
        self.assertTrue(card["actions"])
        self.assertEqual(result["clause_review"]["status"], "review_required")
        self.assertIsNone(result["clause_review"]["suggestion"])
        self.assertEqual(result["clause_review"]["evidence"], [])
