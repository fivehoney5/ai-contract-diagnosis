"""Let an optional model select a grounded explanation from public candidates."""


def rank_trust_evidence(evidence, select_explanation=None):
    if not evidence:
        return []
    if select_explanation is None:
        return evidence

    candidates = [
        {"id": item["id"], "title": item["title"], "summary": item["summary"]}
        for item in evidence
    ]
    approved = {item["id"] for item in candidates}
    try:
        selected_id = select_explanation({
            "signal": "TRUST_REGISTERED",
            "instruction": "사용자에게 보여줄 공개 근거의 id 하나를 반환하세요.",
            "candidates": candidates,
        })
    except Exception:
        return evidence
    if not isinstance(selected_id, str):
        return evidence
    if selected_id not in approved:
        return evidence
    return sorted(evidence, key=lambda item: item["id"] != selected_id)
