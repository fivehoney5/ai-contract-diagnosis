"""Review an extracted security-interest clause locally, without a model call."""
import json
import re
import sys

from .demo_clause_review import review_demo_clause

SHORT_CLAUSE = "임대인은 잔금 지급일까지 임차주택에 저당권 등 담보권을 설정하지 않는다."
COVERED_CLAUSE = "임대인은 전입신고와 확정일자를 받기로 한 약정일의 다음 날까지 이 주택에 저당권 등 담보권을 설정하지 않기로 한다."
RELATED = re.compile(r"담보|저당권|근저당")


def _normalize(text):
    return re.sub(r"\s+", "", text).rstrip(".。")


def _review_required():
    return {
        "status": "review_required",
        "description": "추출된 문구만으로는 담보권 제한 기간을 확정하기 어려워요. 계약서 원본을 확인해 주세요.",
        "suggestion": None,
        "evidence": [],
    }


def review_extracted_clause(special_terms):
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
        clauses.extend(_normalize(item["text"]) for item in items)

    related = [text for text in clauses if RELATED.search(text)]
    if related == [_normalize(SHORT_CLAUSE)]:
        demo = review_demo_clause("balance_only")
        return {
            "status": "suggest_example",
            "description": "확인한 특약은 담보권 설정을 잔금일까지 제한해요. 전입신고와 확정일자 약정일을 기준으로 제한 기간을 확인해 보세요.",
            "suggestion": demo["suggestion"],
            "evidence": demo["evidence"],
        }
    if related == [_normalize(COVERED_CLAUSE)]:
        return {
            "status": "example_matched",
            "description": "확인한 문구에는 전입신고와 확정일자 약정일 다음 날까지 담보권 설정을 제한한다는 내용이 있어요.",
            "suggestion": None,
            "evidence": [],
        }
    return _review_required()


if __name__ == "__main__":
    analysis = json.loads(sys.stdin.buffer.read())
    report = review_extracted_clause(analysis.get("special_terms"))
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
