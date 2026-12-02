import unittest
from unittest.mock import patch

from ai.report_cards import enrich_analysis_result
from ai.report_retrieval import _retrieve_lease_right_sources


class ReportRetrievalTests(unittest.TestCase):
    def setUp(self):
        _retrieve_lease_right_sources.cache_clear()
        self.addCleanup(_retrieve_lease_right_sources.cache_clear)
        self.analysis = {
            "analysis_id": "synthetic",
            "grade": "주의",
            "flags": [
                {"code": "LEASE_RIGHT_REGISTERED", "level": "주의"},
                {"code": "TRUST_REGISTERED", "level": "주의"},
            ],
        }

    def test_report_adds_ranked_public_evidence_only_to_the_matching_card(self):
        result = enrich_analysis_result(self.analysis)
        self.assertEqual(result["grade"], self.analysis["grade"])
        self.assertEqual(result["flags"], self.analysis["flags"])
        lease, trust = result["report_cards"]
        self.assertEqual(
            [item["id"] for item in lease["evidence"]][-2:],
            ["law:001248:제3조의3", "qna:5313"],
        )
        self.assertFalse(any(item["id"].startswith(("law:", "qna:")) for item in trust["evidence"]))
        lease["evidence"][-1]["summary"] = "changed"
        fresh = enrich_analysis_result(self.analysis)["report_cards"][0]
        self.assertNotEqual(fresh["evidence"][-1]["summary"], "changed")

    def test_unavailable_corpus_preserves_the_existing_guide(self):
        with patch("ai.report_retrieval.search_public_corpus", side_effect=ValueError("invalid corpus")):
            with self.assertLogs("ai.report_retrieval", level="WARNING"):
                lease = enrich_analysis_result(self.analysis)["report_cards"][0]
        self.assertTrue(lease["evidence"])
        self.assertTrue(all(item["id"].startswith("guide:") for item in lease["evidence"]))
