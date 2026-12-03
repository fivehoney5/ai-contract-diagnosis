"""Review extracted lease clauses locally, without a model call."""
import json
import re
import sys

from .demo_clause_review import review_demo_clause
from .public_evidence import DEPOSIT_RETURN_EVIDENCE, resolve_evidence
from .runtime_retrieval import evidence_for

SHORT_CLAUSE = "임대인은 잔금 지급일까지 임차주택에 저당권 등 담보권을 설정하지 않는다."
COVERED_CLAUSE = "임대인은 전입신고와 확정일자를 받기로 한 약정일의 다음 날까지 이 주택에 저당권 등 담보권을 설정하지 않기로 한다."
RELATED = re.compile(r"담보|저당권|근저당")
DEPOSIT_RETURN = re.compile(r"보증금[^.!?]*(?:반환|돌려)")
RETURN_DEFERRAL = re.compile(
    r"(?:새(?:로운)?|다음)(?:임차인|세입자)[^.!?]*(?:때|뒤|후)[^.!?]*(?:반환|돌려)"
    r"|(?:반환|돌려주)[^.!?]*(?:미룰수|유예할수|연기할수)"
    r"|(?:계약종료(?:일)?|임대차종료(?:일)?|계약만료(?:일)?)"
    r"(?:로부터|부터|후)\d+(?:개월|일)이내"
)
DEFERRAL_EXCEPTION = re.compile(r"미루지않|유예하지않|연기하지않|(?:미룰|유예할|연기할)수없|관계없이|무관하게")


def _mentions_return_deferral(text):
    return (
        DEPOSIT_RETURN.search(text)
        and RETURN_DEFERRAL.search(text)
        and not DEFERRAL_EXCEPTION.search(text)
    )


def _normalize(text):
    return re.sub(r"\s+", "", text).rstrip(".。")


def _review_required(description=None):
    return {
        "status": "review_required",
        "description": description or "추출된 문구만으로는 담보권 제한 기간을 확정하기 어려워요. 계약서 원본을 확인해 주세요.",
        "suggestion": None,
        "evidence": [],
    }


def review_extracted_clause(special_terms, *, retrieve=None):
    terms = special_terms or {}
    statuses = terms.get("section_status") or {}
    if (
        terms.get("extraction_status") != "ok"
        or statuses.get("base_terms") not in {"read", "empty"}
        or statuses.get("custom_terms") not in {"read", "empty"}
        or "LOW_OCR_CONFIDENCE" in (terms.get("warnings") or [])
    ):
        return {
            "status": "unreadable",
            "description": "특약 구역을 확인할 수 없어요. 계약서 원본을 확인해 주세요.",
            "suggestion": None,
            "evidence": [],
        }

    clauses = []
    for section in ("base_terms", "custom_terms"):
        if statuses[section] == "empty":
            continue
        items = terms.get(section) or []
        if not items or any(not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip() for item in items):
            return _review_required()
        if any(RELATED.search(_normalize(item.get("note") or "")) for item in items):
            return _review_required()
        for item in items:
            text = _normalize(item["text"])
            if section == "base_terms" and terms.get("form") == "standard_2023":
                number = str(item.get("no"))
                if number == "2" and text.startswith("임대인이위특약에위반하여") and "해제" in text:
                    continue
                if number == "1" and text.endswith("담보권을설정할수없다") and all(
                    marker in text for marker in ("전입신고", "확정일자", "약정일자의다음날까지")
                ):
                    text = _normalize(COVERED_CLAUSE)
            clauses.append(text)

    if any(_mentions_return_deferral(text) for text in clauses):
        description = (
            "보증금 반환 시기를 늦추거나 다음 임차인과 연결하는 표현이 있어요. "
            "계약서 원본에서 반환 시점과 조건을 확인해 주세요."
        )
        evidence = (evidence_for("return_delay", retrieve) if retrieve is not None else []) or resolve_evidence(DEPOSIT_RETURN_EVIDENCE)
        if not evidence:
            return _review_required(description)
        return {
            "status": "suggest_example",
            "description": description,
            "suggestion": {
                "label": "보증금 반환 특약 수정 예시",
                "text": (
                    "임대차가 종료되면 임대인은 임차인이 주택을 인도하는 것과 동시에 보증금을 반환한다. "
                    "임대인은 새 임차인의 계약 체결이나 입주를 보증금 반환의 조건으로 삼지 않는다."
                ),
                "notice": "협의용 예시예요. 계약 원문과 반환 조건을 중개사 또는 법률 전문가와 함께 확인하세요.",
            },
            "evidence": evidence,
        }

    related = [text for text in clauses if RELATED.search(text)]
    if related == [_normalize(SHORT_CLAUSE)]:
        demo = review_demo_clause("balance_only")
        return {
            "status": "suggest_example",
            "description": "확인한 특약은 담보권 설정을 잔금일까지 제한해요. 전입신고와 확정일자 약정일을 기준으로 제한 기간을 확인해 보세요.",
            "suggestion": demo["suggestion"],
            "evidence": (evidence_for("security_interest", retrieve) if retrieve is not None else []) or demo["evidence"],
        }
    if related and all(text == _normalize(COVERED_CLAUSE) for text in related):
        return {
            "status": "example_matched",
            "description": "확인한 문구에는 전입신고와 확정일자 약정일 다음 날까지 담보권 설정을 제한한다는 내용이 있어요.",
            "suggestion": None,
            "evidence": [],
        }
    if not related:
        demo = review_demo_clause("balance_only")
        description = "읽은 특약에서 담보권 설정 제한 문구를 찾지 못했어요. 계약서 원본을 확인해 주세요."
        evidence = (evidence_for("security_interest", retrieve) if retrieve is not None else []) or demo["evidence"]
        if not evidence:
            return _review_required(description)
        return {
            "status": "suggest_example",
            "description": description,
            "suggestion": {
                **demo["suggestion"],
                "label": "담보권 설정 제한 추가 예시",
                "notice": "협의용 예시예요. 계약 원문과 담보권 설정 제한 기간을 중개사 또는 법률 전문가와 함께 확인하세요.",
            },
            "evidence": evidence,
        }
    return _review_required()


if __name__ == "__main__":
    analysis = json.loads(sys.stdin.buffer.read())
    report = review_extracted_clause(analysis.get("special_terms"))
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
