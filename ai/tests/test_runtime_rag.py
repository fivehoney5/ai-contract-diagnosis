import unittest
from unittest.mock import patch

from ai.clause_review import SHORT_CLAUSE
from ai.report_cards import enrich_analysis_result
from ai.runtime_retrieval import make_retriever


def analysis(clause):
    return {
        "analysis_id": "synthetic", "grade": "주의",
        "flags": [{"code": code, "level": "확인필요"} for code in (
            "LEASE_RIGHT_REGISTERED", "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED", "TRUST_REGISTERED",
        )],
        "special_terms": {
            "extraction_status": "ok", "section_status": {"base_terms": "empty", "custom_terms": "read"},
            "custom_terms": [{"text": clause}],
        },
    }


class RuntimeRagTests(unittest.TestCase):
    def test_all_report_topics_use_public_queries(self):
        original = analysis("보증금은 새 임차인이 들어온 뒤에 돌려준다. PRIVATE_MARKER")
        retrieve = make_retriever()
        calls = []

        def record(query, **kwargs):
            calls.append(query)
            return retrieve(query, **kwargs)

        result = enrich_analysis_result(original, retrieve=record)
        cards = {card["code"]: {item["id"] for item in card["evidence"]} for card in result["report_cards"]}
        self.assertIn("law:001248:제3조의3", cards["LEASE_RIGHT_REGISTERED"])
        self.assertIn("prec:605771", cards["LEASE_RIGHT_REGISTERED"])
        self.assertNotIn("prec:605771", cards["TRUST_REGISTERED"])
        self.assertIn("law:001248:제3조의6", cards["HIDDEN_SENIOR_CLAIM_CHECK_NEEDED"])
        self.assertIn("incident:hug:trust-consent", cards["TRUST_REGISTERED"])
        review_ids = [item["id"] for item in result["clause_review"]["evidence"]]
        self.assertIn("qna:2464", review_ids)
        self.assertIn("template:moj:lease-2023-article-9", review_ids)
        self.assertNotIn("template:moj:lease-2023-3", review_ids)
        self.assertNotIn("PRIVATE_MARKER", result["clause_review"]["suggestion"]["text"])
        self.assertNotIn("PRIVATE_MARKER", " ".join(calls))
        self.assertEqual((result["grade"], result["flags"]), (original["grade"], original["flags"]))

    def test_grounded_plan_uses_retrieved_template_and_verified_ids(self):
        calls = []

        def compose(payload):
            calls.append(payload)
            if payload["topic"] == "trust":
                ids = ["incident:hug:trust-consent", "incident:hug:unfulfilled-release"]
            else:
                ids = [payload["template_id"], "case:sc:99da9981"]
            return {"evidence_ids": ids, "template_id": payload["template_id"]}

        original = analysis(SHORT_CLAUSE)
        original["special_terms"]["section_text"] = "PRIVATE_MARKER"
        result = enrich_analysis_result(original, retrieve=make_retriever(), compose=compose)
        review = result["clause_review"]
        self.assertEqual(review["evidence"][0]["id"], "template:moj:lease-2023-1")
        self.assertIn("다음 날 0시", review["description"])
        self.assertNotIn("PRIVATE_MARKER", str(calls))
        invalid = enrich_analysis_result(
            original, retrieve=make_retriever(),
            compose=lambda _: {"evidence_ids": ["invented"], "template_id": None},
        )
        self.assertEqual(invalid, enrich_analysis_result(original, retrieve=make_retriever()))

    def test_trust_description_uses_only_primary_selected_summary(self):
        original = analysis("특약 예시")
        retrieve = make_retriever()
        baseline = enrich_analysis_result(original, retrieve=retrieve)["report_cards"][2]
        first, second = (entry["id"] for entry in baseline["evidence"][:2])
        for ids in ([first, second], [second, first]):
            with self.subTest(ids=ids):
                report = enrich_analysis_result(
                    original, retrieve=retrieve,
                    compose=lambda _: {"evidence_ids": ids, "template_id": None},
                )["report_cards"][2]
                self.assertEqual([entry["id"] for entry in report["evidence"][:2]], ids)
                self.assertCountEqual(report["evidence"], baseline["evidence"])
                self.assertIn(report["evidence"][0]["summary"], report["description"])
                self.assertNotIn(report["evidence"][1]["summary"], report["description"])

    def test_trust_generated_sentence_requires_supporting_primary_source(self):
        original = analysis("특약 예시")
        retrieve = make_retriever()
        sentence = "서명 전에 신탁회사의 동의 여부를 먼저 확인해 주세요."
        for source, text, accepted in (
            ("guide:hug:trust-consent", sentence, True),
            ("incident:hug:unfulfilled-release", sentence, False),
            ("guide:hug:trust-consent", "이 보증금은 전액 돌려받아요.", False),
        ):
            with self.subTest(source=source, text=text):
                result = enrich_analysis_result(
                    original, retrieve=retrieve,
                    compose=lambda _: {"evidence_ids": [source], "template_id": None, "explanation": text},
                )["report_cards"][2]
                self.assertEqual(result["evidence"][0]["id"], source)
                self.assertEqual(text in result["description"], accepted)
                if not accepted:
                    self.assertIn(result["evidence"][0]["summary"], result["description"])

    def test_extra_risk_cards_attach_only_their_own_public_sources(self):
        original = analysis("특약 예시")
        expected = {
            "REGISTRY_OUTDATED": "incident:hug:same-day-owner-change",
            "OWNERSHIP_RESTRICTED": "qna:6443",
            "SENIOR_BURDEN_HIGH": "incident:hug:senior-claims",
        }
        original["flags"] = [{"code": code, "level": "주의"} for code in expected]
        result = enrich_analysis_result(original, retrieve=make_retriever())
        self.assertEqual((result["grade"], result["flags"]), (original["grade"], original["flags"]))
        for card in result["report_cards"]:
            actual = [item["id"] for item in card["evidence"] if not item["id"].startswith("guide:")]
            self.assertEqual(actual, [expected[card["code"]]])

    def test_hybrid_unavailable_falls_back_to_bm25(self):
        with patch.dict("sys.modules", {"sentence_transformers": None}):
            retrieve = make_retriever("hybrid")
            with self.assertLogs("ai.runtime_retrieval", level="WARNING"):
                results = retrieve("임차권등기명령 보증금 반환", source_type="law", limit=3)
        self.assertEqual(results[0].id, "law:001248:제3조의3")
