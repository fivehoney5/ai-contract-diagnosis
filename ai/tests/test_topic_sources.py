import unittest

from ai.corpus_search import COLLECTIONS, KNOWLEDGE_BASE, _read_records
from ai.runtime_retrieval import TOPICS, evidence_for, make_retriever


class TopicSources(unittest.TestCase):
    def test_approved_sources_are_present_and_reachable_locally(self):
        records = {kind: {r.id: r for r in _read_records(KNOWLEDGE_BASE, kind)}
                   for kind in COLLECTIONS}
        retrieve = make_retriever()
        for topic, rules in TOPICS.items():
            with self.subTest(topic=topic):
                allowed = {}
                for kind, _, summaries in rules:
                    for key in summaries:
                        record = records[kind][key]
                        self.assertTrue(record.text.strip())
                        self.assertTrue(record.url.startswith("https://"))
                        allowed[key] = record
                citations = evidence_for(topic, retrieve)
                self.assertTrue(citations)
                for citation in citations:
                    self.assertEqual(citation["url"], allowed[citation["id"]].url)
                    self.assertTrue(citation["summary"].strip())

    def test_jeonse_case_is_context_only(self):
        from ai.report_cards import enrich_analysis_result

        flag = {"code": "JEONSE_RATIO_HIGH", "level": "주의"}
        analysis = {"analysis_id": "sample", "grade": "주의", "flags": [flag, flag]}
        for retrieve in (make_retriever(), None, lambda *args, **kwargs: []):
            result = enrich_analysis_result(analysis, retrieve=retrieve)
            self.assertEqual(result["grade"], "주의")
            card, = result["report_cards"]
            self.assertEqual(card["evidence"][0]["id"], "incident:hug:underwater-lease")
            self.assertIn("서비스 기준", card["description"])
            self.assertNotIn("%", card["description"])

    def test_trust_sentence_falls_back_on_missing_conditions_or_guarantees(self):
        from ai.grounded_draft import apply_grounded_draft

        source = evidence_for("trust", make_retriever())
        consent = next(e for e in source if e["id"] == "incident:hug:trust-consent")
        for phrase in ("계약 전에 확인해 주세요.", "신탁회사 동의가 있으면 무조건 안전해요.",
                       "보증금을 반드시 돌려받아요.", "계약 전에 신탁회사의 동의를 확인해 주세요. 100% 안전해요."):
            plan = {"evidence_ids": [consent["id"]], "template_id": None, "explanation": phrase}
            result = apply_grounded_draft(
                {"evidence": source}, topic="trust", compose=lambda _: plan, primary_summary_base="신탁",
            )
            self.assertEqual(result["description"], "신탁 " + consent["summary"])
