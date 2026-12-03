"""Check the rehearsal Gemini model using a synthetic report and public sources."""

import argparse
import json
import sys
from pathlib import Path

import httpx

from app.clients.gemini import GeminiEvidenceSelector

DEFAULT_MODEL = "gemini-3.5-flash-lite"
REPO_ROOT = Path(__file__).resolve().parents[3]
FINISH_REASONS = {"STOP", "MAX_TOKENS", "SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "OTHER"}


def check_model(key, model, timeout, *, post=None):
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from ai.grounded_draft import validated_trust_explanation
    from ai.report_cards import enrich_analysis_result
    from ai.runtime_retrieval import make_retriever

    diagnostics = {"model": model, "http_status": None, "finish_reason": None}

    def capture(*args, **kwargs):
        response = (post or httpx.post)(*args, **kwargs)
        diagnostics["http_status"] = response.status_code
        if response.is_success:
            try:
                reason = response.json()["candidates"][0]["finishReason"]
                diagnostics["finish_reason"] = reason if reason in FINISH_REASONS else "UNKNOWN"
            except (KeyError, IndexError, TypeError, ValueError):
                pass
        return response

    selector = GeminiEvidenceSelector(key, model, timeout, post=capture)
    analysis = {
        "analysis_id": "rehearsal-synthetic",
        "grade": "주의",
        "flags": [{"code": "TRUST_REGISTERED", "level": "주의"}],
    }
    retrieve = make_retriever()
    baseline = enrich_analysis_result(analysis, retrieve=retrieve)["report_cards"][0]
    plan = None

    def compose(payload):
        nonlocal plan
        plan = selector.compose(payload)
        return plan

    card = enrich_analysis_result(analysis, retrieve=retrieve, compose=compose)["report_cards"][0]
    evidence = {item["id"]: item["summary"] for item in baseline["evidence"]}
    ids = plan.get("evidence_ids") if isinstance(plan, dict) else None
    valid_ids = (
        isinstance(ids, list) and 1 <= len(ids) <= 2
        and all(isinstance(item, str) and item in evidence for item in ids)
        and len(set(ids)) == len(ids)
    )
    shown_ids = [item["id"] for item in card["evidence"]]
    accepted = (
        diagnostics["finish_reason"] == "STOP" and valid_ids
        and set(plan) in ({"evidence_ids", "template_id"}, {"evidence_ids", "template_id", "explanation"})
        and plan["template_id"] is None
        and shown_ids[:len(ids)] == ids
        and (validated_trust_explanation(plan.get("explanation"), ids) or evidence[ids[0]]) in card["description"]
    )
    return {
        **diagnostics, "passed": bool(accepted), "accepted_public_ids": ids if accepted else [],
        "order_changed": shown_ids != list(evidence),
        "generated_explanation_applied": bool(
            accepted and validated_trust_explanation(plan.get("explanation"), ids)
        ),
    }


def main():
    from app.core.config import get_settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="Override GEMINI_MODEL for this check")
    args = parser.parse_args()
    settings = get_settings()
    key = (settings.gemini_api_key.get_secret_value() or settings.llm_api_key.get_secret_value()).strip()
    if not key:
        parser.error("Set GEMINI_API_KEY in the server environment or repository .env")
    model = (args.model or settings.gemini_model).strip() or DEFAULT_MODEL
    try:
        result = check_model(key, model, settings.gemini_timeout)
    except ValueError as exc:
        parser.error(str(exc))
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
