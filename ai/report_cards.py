"""Build report cards from the document analysis result."""
import json
import sys

from .clause_review import review_extracted_clauses
from .grounded_explanation import rank_trust_evidence
from .grounded_draft import TEMPLATE_ID, apply_grounded_draft
from .public_evidence import OTHER_TENANT_EVIDENCE, resolve_evidence
from .registry_evidence import (
    load_registry_guides,
    load_restriction_guides,
    load_lease_right_guides,
    search_lease_right_guides,
    load_trust_guides,
    search_registry_guides,
    search_restriction_guides,
    search_trust_guides,
)
from .report_retrieval import lease_right_citations
from .runtime_retrieval import evidence_for


def build_senior_burden_card(flag, price_card):
    ratio = price_card.get("senior_burden_ratio")
    if ratio is None:
        ratio = flag.get("value")
    description = "분석 결과에서 선순위 부담률에 대한 확인이 필요해요."
    if ratio is not None:
        description = (
            f"선순위 금액과 보증금의 합계가 추정 시세의 {ratio:.2%}예요."
        )
    deposit = price_card.get("deposit")
    senior = price_card.get("senior_amount_used")
    price = price_card.get("estimated_price")
    if all(amount is not None for amount in (deposit, senior, price)) and price > 0:
        description += f" 계산에 쓴 금액은 보증금 {deposit:,}원, 선순위 {senior:,}원, 추정 시세 {price:,}원이에요."
    confidence_label = price_card.get("confidence_label")
    if confidence_label:
        description += f" ({confidence_label})"
    return {
        "code": flag["code"],
        "level": flag["level"],
        "title": "선순위 부담률 확인",
        "description": description,
        "actions": ["분석에 사용된 선순위 금액과 시세 산정 근거를 확인해 주세요."],
        "evidence": [],
    }


def build_registry_card(flag, evidence):
    age = flag.get("value")
    description = "분석에 사용한 등기부의 발급·열람일이 서비스 기준보다 오래됐어요."
    if isinstance(age, int) and age >= 0:
        description = f"분석에 사용한 등기부의 발급·열람일은 {age}일 전이에요."
    actions = ["최신 등기부를 준비해 다시 확인해 주세요."]
    if evidence:
        actions.append("잔금 지급 직전에 등기부의 권리관계를 다시 확인해 주세요.")
        description += f" {evidence[0]['summary']}"
    return {
        "code": flag["code"],
        "level": flag["level"],
        "title": "등기부 재확인",
        "description": description,
        "actions": actions,
        "evidence": evidence,
    }


TRUST_DESCRIPTION = "분석한 등기부에서 신탁등기가 확인됐어요."


def build_trust_card(flag, evidence, select_explanation=None):
    description = TRUST_DESCRIPTION
    evidence = rank_trust_evidence(evidence, select_explanation)
    if evidence:
        description += f" {evidence[0]['summary']}"
    return {
        "code": flag["code"],
        "level": flag["level"],
        "title": "신탁등기 확인",
        "description": description,
        "actions": ["신탁원부를 확인하고 계약 상대방의 임대 권한과 신탁회사 동의 여부를 확인해 주세요."],
        "evidence": evidence,
    }


def build_report(analysis, *, registry_guides=None, trust_guides=None, restriction_guides=None, lease_right_guides=None, select_explanation=None, retrieve=None, compose=None):
    cards = []
    seen = set()
    for flag in analysis.get("flags", []):
        code = flag["code"]
        if code in seen:
            continue
        seen.add(code)
        if code == "JEONSE_RATIO_HIGH":
            evidence = evidence_for("jeonse_ratio", retrieve) if retrieve is not None else []
            evidence = evidence or resolve_evidence({
                "incident:hug:underwater-lease": "HUG는 계약 종료 후 보증금을 돌려받지 못한 사례를 소개해요.",
            })
            if evidence:
                cards.append({
                    "code": code, "level": flag["level"], "title": "전세가율 확인",
                    "description": "전세가율은 보증금을 추정 시세로 나눈 값이에요. 아래 HUG 사례는 위험을 설명하는 참고 자료예요. 등급은 서비스 기준으로 정해요.",
                    "actions": ["주변 실거래가와 보증금을 비교하고 등기부에서 앞선 권리도 확인하세요."],
                    "evidence": evidence,
                })
        elif code == "SENIOR_BURDEN_HIGH":
            card = build_senior_burden_card(flag, analysis.get("price_card") or {})
            if retrieve is not None:
                card["evidence"] = evidence_for("senior_burden", retrieve)
            cards.append(card)
        elif code == "REGISTRY_OUTDATED":
            guides = load_registry_guides() if registry_guides is None else registry_guides
            evidence = search_registry_guides(guides)
            if registry_guides is None and retrieve is not None:
                evidence.extend(evidence_for("registry_recheck", retrieve))
            cards.append(build_registry_card(flag, evidence))
        elif code == "OWNERSHIP_RESTRICTED":
            guides = load_restriction_guides() if restriction_guides is None else restriction_guides
            evidence = search_restriction_guides(guides)
            if restriction_guides is None and retrieve is not None:
                evidence.extend(evidence_for("ownership_restriction", retrieve))
            count = flag.get("value")
            description = "분석한 등기부에서 소유권을 제한하는 등기 항목이 확인됐어요."
            if type(count) is int and count > 0:
                description = f"분석한 등기부에서 소유권을 제한하는 등기 항목이 {count}건 확인됐어요."
            cards.append({
                "code": code,
                "level": flag["level"],
                "title": "소유권 제한 등기 확인",
                "description": description,
                "actions": ["최신 등기부 갑구에서 해당 등기의 종류와 현재 상태를 확인해 주세요."],
                "evidence": evidence,
            })
        elif code == "LEASE_RIGHT_REGISTERED":
            guides = load_lease_right_guides() if lease_right_guides is None else lease_right_guides
            evidence = search_lease_right_guides(guides)
            if lease_right_guides is None:
                evidence.extend(lease_right_citations() if retrieve is None else evidence_for('lease', retrieve))
            cards.append({
                "code": code,
                "level": flag["level"],
                "title": "임차권등기 확인",
                "description": "분석한 등기부에서 임차권등기가 확인됐어요.",
                "actions": ["최신 등기부 을구에서 임차권등기의 현재 상태와 설정 경위를 확인해 주세요."],
                "evidence": evidence,
            })
        elif code == "TRUST_REGISTERED":
            guides = load_trust_guides() if trust_guides is None else trust_guides
            evidence = search_trust_guides(guides)
            if trust_guides is None and retrieve is not None:
                evidence.extend(evidence_for("trust", retrieve))
            card = build_trust_card(flag, evidence, select_explanation if compose is None else None)
            cards.append(apply_grounded_draft(
                card, topic="trust", compose=compose, primary_summary_base=TRUST_DESCRIPTION,
            ))
        elif code == "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED":
            cards.append({
                "code": code,
                "level": flag["level"],
                "title": "다른 세대 선순위 보증금 확인",
                "description": "등기부만으로는 다른 세대의 임대차 보증금을 확인하기 어려워요.",
                "actions": [
                    "전입세대확인서에서 전입 세대를 확인해 주세요.",
                    "보증금 금액은 임대인에게 확정일자 부여현황을 요청해 확인해 주세요.",
                    "사진 등기부에서 건물 유형을 확인하기 어렵다면 표제부가 나온 쪽을 함께 올려 주세요.",
                    "확인한 합계를 업로드 화면의 「다른 세대의 선순위 보증금 합계」에 입력해 다시 분석해 주세요.",
                ],
                "evidence": (evidence_for("other_tenants", retrieve) if retrieve is not None else [])
                or resolve_evidence(OTHER_TENANT_EVIDENCE),
            })
        elif code == "SPECIAL_TERMS_CHECK_NEEDED":
            cards.append({
                "code": flag["code"],
                "level": flag["level"],
                "title": "특약 확인 필요",
                "description": "계약서의 특약 중 읽지 못한 부분이 있어 내용을 확인할 수 없었어요.",
                "actions": ["계약서 원본에서 읽지 못한 특약을 확인해 주세요."],
                "evidence": [],
            })

    return {
        "analysis_id": analysis["analysis_id"],
        "grade": analysis["grade"],
        "report_cards": cards,
    }


def enrich_analysis_result(analysis, *, select_explanation=None, retrieve=None, compose=None):
    """Add report cards and local clause review before persisting the analysis."""
    result = {**analysis, "report_cards": build_report(analysis, select_explanation=select_explanation, retrieve=retrieve, compose=compose)["report_cards"]}
    if analysis.get("special_terms") is not None:
        reviews = review_extracted_clauses(analysis["special_terms"], retrieve=retrieve)
        for index, review in enumerate(reviews):
            if review.get("suggestion") and any(e["id"] == TEMPLATE_ID for e in review["evidence"]):
                reviews[index] = apply_grounded_draft(review, topic="security_interest", compose=compose)
        result["clause_review"] = reviews[0]
        result["clause_reviews"] = reviews
    return result


if __name__ == "__main__":
    report = build_report(json.loads(sys.stdin.buffer.read()))
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
