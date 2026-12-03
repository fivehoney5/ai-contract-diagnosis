import json
import unittest

import httpx

from app.services.check_gemini import check_model


class RehearsalCheckTests(unittest.TestCase):
    def response(self, reason, ids):
        def post(url, **kwargs):
            self.assertIn("gemini-test:generateContent", url)
            self.assertEqual(kwargs["headers"]["x-goog-api-key"], "fake-test-key")
            return httpx.Response(200, request=httpx.Request("POST", url), json={"candidates": [{
                "finishReason": reason,
                "content": {"parts": [{"text": json.dumps({"evidence_ids": ids, "template_id": None})}]},
            }]})
        return post

    def test_retrieved_candidate_is_reflected_without_secret_in_output(self):
        record_id = "incident:hug:trust-consent"
        result = check_model("fake-test-key", "gemini-test", 5, post=self.response("STOP", [record_id]))
        self.assertTrue(result["passed"])
        self.assertEqual(result["accepted_public_ids"], [record_id])
        self.assertTrue(result["order_changed"])
        self.assertNotIn("fake-test-key", str(result))

    def test_truncated_and_unknown_responses_are_reported_as_failures(self):
        for reason in ("MAX_TOKENS", "STOP"):
            result = check_model("fake-test-key", "gemini-test", 5, post=self.response(reason, ["invented"]))
            self.assertFalse(result["passed"])
            self.assertEqual(result["finish_reason"], reason)
            self.assertEqual(result["accepted_public_ids"], [])

    def test_timeout_and_quota_error_keep_default_public_card(self):
        from pathlib import Path
        import sys
        from unittest.mock import patch
        from app.clients.gemini import GeminiEvidenceSelector

        root = str(Path(__file__).resolve().parents[2])
        with patch.object(sys, "path", [root, *sys.path]):
            from ai.report_cards import enrich_analysis_result
            from ai.runtime_retrieval import make_retriever

        analysis = {
            "analysis_id": "simulated-failure", "grade": "위험",
            "flags": [{"code": "TRUST_REGISTERED", "level": "위험"}],
        }
        retrieve = make_retriever()
        baseline = enrich_analysis_result(analysis, retrieve=retrieve)
        self.assertTrue(baseline["report_cards"][0]["evidence"])

        for status in (None, 429):
            with self.subTest(status=status):
                def post(url, **kwargs):
                    if status is None:
                        raise httpx.ReadTimeout("simulated timeout")
                    return httpx.Response(status, request=httpx.Request("POST", url))

                selector = GeminiEvidenceSelector("fake-test-key", "gemini-test", 5, post=post)
                with self.assertLogs("app.clients.gemini", level="WARNING"):
                    result = enrich_analysis_result(analysis, retrieve=retrieve, compose=selector.compose)
                self.assertEqual(result, baseline)
