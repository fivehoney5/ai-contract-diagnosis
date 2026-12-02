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
