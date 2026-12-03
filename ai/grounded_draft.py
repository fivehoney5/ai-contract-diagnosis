"""Render explanations and example clauses from a validated model plan."""
import re

from .clause_review import COVERED_CLAUSE

TEMPLATE_ID = "template:moj:lease-2023-1"

TRUST_CONSENT_SOURCES = {"guide:hug:trust-consent", "guide:hug:trust-register", "incident:hug:trust-consent"}
TRUST_SENTENCE = re.compile(
    r"(?:계약 전(?:에)?|서명 전(?:에)?) "
    r"신탁회사의? 동의(?: 여부)?를 (?:먼저 )?확인(?:해|하여) 주세요[.]"
)


def validated_trust_explanation(value, selected_ids):
    """Allow plain wording for one reviewed action tied to the primary source."""
    if not isinstance(value, str) or not selected_ids or selected_ids[0] not in TRUST_CONSENT_SOURCES:
        return None
    sentence = value.strip()
    return sentence if TRUST_SENTENCE.fullmatch(sentence) else None


def apply_grounded_draft(item, *, topic, compose, primary_summary_base=None):
    evidence = item.get("evidence", [])
    by_id = {entry["id"]: entry for entry in evidence}
    proposed_template = TEMPLATE_ID if topic == "security_interest" and TEMPLATE_ID in by_id else None
    if compose is None or not by_id:
        return item

    payload = {
        "topic": topic,
        "evidence": [
            {field: entry[field] for field in ("id", "title", "summary")}
            for entry in evidence
        ],
        "template_id": proposed_template,
    }
    try:
        plan = compose(payload)
    except Exception:
        return item
    expected = {"evidence_ids", "template_id"}
    if not isinstance(plan, dict) or not expected <= plan.keys():
        return item
    allowed = expected | ({"explanation"} if topic == "trust" else set())
    if plan.keys() - allowed:
        return item
    ids = plan["evidence_ids"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= 2:
        return item
    if any(not isinstance(record_id, str) or record_id not in by_id for record_id in ids):
        return item
    if len(set(ids)) != len(ids):
        return item

    template_id = plan["template_id"]
    if template_id is not None and (
        proposed_template is None or template_id != proposed_template or template_id not in ids
    ):
        return item

    if primary_summary_base is None:
        description = " ".join([
            item["description"],
            *(by_id[key]["summary"] for key in ids if by_id[key]["summary"] not in item["description"]),
        ])
    else:
        explanation = validated_trust_explanation(plan.get("explanation"), ids) if topic == "trust" else None
        description = f"{primary_summary_base} {explanation or by_id[ids[0]]['summary']}"

    updated = {
        **item,
        "description": description,
        "evidence": [*(by_id[key] for key in ids), *(entry for entry in evidence if entry["id"] not in ids)],
    }
    if template_id is not None and item.get("suggestion"):
        updated["suggestion"] = {**item["suggestion"], "text": COVERED_CLAUSE}
    return updated
