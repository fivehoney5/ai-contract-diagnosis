"""Gemini adapter for selecting an ID from public evidence candidates."""

import json
import logging
import re

import httpx

logger = logging.getLogger(__name__)
API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiEvidenceSelector:
    def __init__(self, api_key: str, model: str, timeout: float, *, post=None):
        if not re.fullmatch(r"gemini-[a-zA-Z0-9.-]+", model):
            raise ValueError("GEMINI_MODEL must be a Gemini model ID")
        self._api_key = api_key
        self._url = f"{API_ROOT}/{model}:generateContent"
        self._timeout = timeout
        self._post = post

    def __call__(self, payload: dict) -> str | None:
        candidates = [
            {field: item[field] for field in ("id", "title", "summary")}
            for item in payload["candidates"]
        ]
        if not candidates:
            return None
        public_json = json.dumps(candidates, ensure_ascii=False)
        prompt = (
            "신탁등기 확인 안내에 가장 적합한 공개 근거를 아래 목록에서 하나 고르세요. "
            "다른 문장이나 따옴표 없이 선택한 근거의 id만 한 줄로 반환하세요.\n"
            f"{public_json}"
        )
        text = self._request(prompt)
        return text if any(item["id"] == text for item in candidates) else None

    def compose(self, payload):
        is_trust = payload["topic"] == "trust"
        public_json = json.dumps(payload, ensure_ascii=False)
        prompt = (
            '검토용 근거를 최대 두 건 골라 JSON 객체 하나로 응답하세요. '
            'evidence_ids와 template_id를 반환하세요. '
            'template_id는 추천할 공개 계약서 예시가 evidence_ids에 들어 있을 때만 쓰고, 그 외에는 null을 반환하세요. '
            + (
                '첫 근거가 신탁회사 동의를 설명하면 explanation에 그 확인 행동을 짧은 한 문장으로 써 주세요. '
                '예: 계약 전에 신탁회사의 동의 여부를 확인해 주세요. '
                '그 행동을 뒷받침하지 않는 근거면 explanation은 null로 쓰세요. '
                if is_trust else ''
            )
            + '새로운 사실이나 법률 판단은 쓰지 마세요.\n' + public_json
        )
        candidate_ids = [item["id"] for item in payload["evidence"]]
        if not candidate_ids:
            return None
        template = payload["template_id"]
        template_schema = {"type": "null"} if template is None else {
            "anyOf": [{"type": "null"}, {"type": "string", "enum": [template]}],
        }
        schema = {
            "type": "object",
            "properties": {
                "evidence_ids": {
                    "type": "array", "minItems": 1, "maxItems": 2,
                    "items": {"type": "string", "enum": candidate_ids},
                },
                "template_id": template_schema,
            },
            "required": ["evidence_ids", "template_id"],
            "additionalProperties": False,
        }
        if is_trust:
            schema["properties"]["explanation"] = {"anyOf": [{"type": "string"}, {"type": "null"}]}
            schema["required"].append("explanation")
        text = self._request(prompt, schema=schema)
        if text is None:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return None

    def _request(self, prompt, *, schema=None):
        generation = {"temperature": 0, "maxOutputTokens": 512}
        if schema is not None:
            generation["responseMimeType"] = "application/json"
            generation["responseJsonSchema"] = schema
        try:
            response = (self._post or httpx.post)(
                self._url,
                headers={"x-goog-api-key": self._api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": generation,
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            candidate = response.json()["candidates"][0]
            if candidate.get("finishReason") != "STOP":
                return None
            text = "".join(
                part.get("text", "") for part in candidate["content"]["parts"]
                if not part.get("thought")
            ).strip()
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            logger.warning("Gemini evidence selection unavailable")
            return None
        return text
