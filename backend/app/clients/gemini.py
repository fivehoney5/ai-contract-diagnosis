"""Gemini adapter for selecting an ID from public evidence candidates."""

import json
import logging
import re

import httpx

logger = logging.getLogger(__name__)
API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiEvidenceSelector:
    def __init__(self, api_key: str, model: str, timeout: float):
        if not re.fullmatch(r"gemini-[a-zA-Z0-9.-]+", model):
            raise ValueError("GEMINI_MODEL must be a Gemini model ID")
        self._api_key = api_key
        self._url = f"{API_ROOT}/{model}:generateContent"
        self._timeout = timeout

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
        try:
            response = httpx.post(
                self._url,
                headers={"x-goog-api-key": self._api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0, "maxOutputTokens": 256},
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
        return text if any(item["id"] == text for item in candidates) else None
