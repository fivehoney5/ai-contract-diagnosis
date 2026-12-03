import json
import unittest
from unittest.mock import patch

import httpx

from app.clients.gemini import GeminiEvidenceSelector

CANDIDATES = [
    {"id": "guide:first", "title": "첫 번째 안내", "summary": "공개 요약"},
    {"id": "guide:second", "title": "두 번째 안내", "summary": "공개 요약"},
]


def gemini_reply(text, finish_reason="STOP"):
    return httpx.Response(
        200,
        request=httpx.Request("POST", "https://example.test"),
        json={"candidates": [{
            "finishReason": finish_reason, "content": {"parts": [{"text": text}]},
        }]},
    )


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.selector = GeminiEvidenceSelector("fake-test-key", "gemini-test", 5)

    def test_request_only_includes_public_evidence(self):
        candidate = {**CANDIDATES[0], "address": "PRIVATE_ADDRESS"}
        payload = {"candidates": [candidate, CANDIDATES[1]], "contract": "PRIVATE_CONTRACT"}
        with patch("app.clients.gemini.httpx.post", return_value=gemini_reply(" guide:second ")) as post:
            self.assertEqual(self.selector(payload), "guide:second")
        request = post.call_args
        self.assertEqual(request.args[0], "https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent")
        self.assertEqual(request.kwargs["headers"]["x-goog-api-key"], "fake-test-key")
        self.assertEqual(request.kwargs["timeout"], 5)
        prompt = request.kwargs["json"]["contents"][0]["parts"][0]["text"]
        self.assertNotIn("PRIVATE_", prompt)
        self.assertNotIn("fake-test-key", prompt)
        self.assertEqual(json.loads(prompt.split("\n", 1)[1]), CANDIDATES)

    def test_unapproved_incomplete_and_failed_responses(self):
        for response in (gemini_reply("invented"), gemini_reply("guide:second", "MAX_TOKENS")):
            with self.subTest(response=response.json()):
                with patch("app.clients.gemini.httpx.post", return_value=response):
                    self.assertIsNone(self.selector({"candidates": CANDIDATES}))
        with patch("app.clients.gemini.httpx.post", side_effect=httpx.ReadTimeout("timed out")):
            with self.assertLogs("app.clients.gemini", level="WARNING"):
                self.assertIsNone(self.selector({"candidates": CANDIDATES}))

    def test_composer_requests_json_and_parses_ranked_ids(self):
        payload = {"topic": "trust", "evidence": CANDIDATES, "template_id": None}
        plan = {"evidence_ids": ["guide:second"], "template_id": None}
        with patch("app.clients.gemini.httpx.post", return_value=gemini_reply(json.dumps(plan))) as post:
            self.assertEqual(self.selector.compose(payload), plan)
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        schema = body["generationConfig"]["responseJsonSchema"]
        self.assertEqual(schema["properties"]["evidence_ids"]["items"]["enum"], ["guide:first", "guide:second"])
        self.assertEqual(schema["properties"]["template_id"], {"type": "null"})
        self.assertEqual(schema["properties"]["explanation"], {"anyOf": [{"type": "string"}, {"type": "null"}]})
        self.assertEqual(json.loads(body["contents"][0]["parts"][0]["text"].split("\n", 1)[1]), payload)

    def test_no_candidates_skip_request(self):
        with patch("app.clients.gemini.httpx.post") as post:
            self.assertIsNone(self.selector({"candidates": []}))
        post.assert_not_called()

    def test_server_dependency_enables_only_when_configured(self):
        from app.api.deps import get_analysis_engine
        from app.core.config import Settings

        self.addCleanup(get_analysis_engine.cache_clear)
        for key, legacy_key, model, enabled in (
            ("", "", "gemini-test", False),
            ("fake-test-key", "", "", False),
            ("fake-test-key", "", "gemini-test", True),
            ("", "legacy-test-key", "gemini-test", True),
        ):
            with self.subTest(model=model, enabled=enabled):
                get_analysis_engine.cache_clear()
                settings = Settings(gemini_api_key=key, llm_api_key=legacy_key, gemini_model=model, _env_file=None)
                with patch("app.api.deps.get_settings", return_value=settings):
                    with patch("app.api.deps.AnalysisEngine.from_document_modules") as factory:
                        get_analysis_engine()
                selector = factory.call_args.kwargs["select_explanation"]
                if enabled:
                    self.assertIsInstance(selector, GeminiEvidenceSelector)
                else:
                    self.assertIsNone(selector)
