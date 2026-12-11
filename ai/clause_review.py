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
TAX_DISCLOSURE_WAIVER = re.compile(
    r"(?:임대인은)?(?:국세및지방세|국세·지방세|국세|지방세)?(?:납세|완납)증명서"
    r"(?:를(?:제시|제출)하지(?:않는다|아니한다|않기로한다|아니하기로한다)"
    r"|(?:를|(?:의)?제시(?:를|는))생략(?:한다|하기로한다))"
)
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


def _read_clauses(special_terms):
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

    return clauses


def _return_review(retrieve):
    description = (
        "보증금 반환 시기를 늦추거나 다음 임차인과 연결하는 표현이 있어요. "
        "계약서 원본에서 반환 시점과 조건을 확인해 주세요."
    )
    evidence = (evidence_for("return_delay", retrieve) if retrieve is not None else []) or resolve_evidence(DEPOSIT_RETURN_EVIDENCE)
    primary = {"qna:2478", "template:moj:lease-2023-article-9"}
    if not any(source["id"] in primary for source in evidence):
        evidence = resolve_evidence(DEPOSIT_RETURN_EVIDENCE)
    if not any(source["id"] in primary for source in evidence):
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


def _tax_review():
    description = "임대인의 납세증명서 제시를 생략한다는 표현이 있어요. 계약 원본과 미납세금 확인 방법을 함께 확인해 주세요."
    evidence = resolve_evidence({
        "law:001248:제3조의7": (
            "임대인은 계약을 체결할 때 국세·지방세 납세증명서를 제시해야 해요. "
            "계약 전에 미납국세와 체납액, 미납지방세를 열람하는 데 각각 동의하면 제시를 대신할 수 있어요."
        ),
    })
    if not evidence:
        return _review_required(description)
    evidence.extend(resolve_evidence({
        "template:moj:lease-2023-3": (
            "표준계약서는 미납·체납 국세나 지방세가 약정한 금액을 넘으면 "
            "임대차 시작일까지 계약을 해제할 수 있도록 정하는 특약 예시를 보여 줘요."
        ),
    }))
    return {
        "status": "suggest_example",
        "description": description,
        "suggestion": {
            "label": "납세증명서 확인 특약 수정 예시",
            "text": "임대인은 계약 체결 시 국세·지방세 납세증명서를 임차인에게 제시한다. 계약 체결 전에 임대인이 미납국세와 체납액, 미납지방세를 열람하는 데 각각 동의한 경우 그 동의로 제시를 대신할 수 있다.",
            "notice": "협의용 예시예요. 계약 원문과 확인 방법을 중개사 또는 법률 전문가와 함께 확인하세요.",
        },
        "evidence": evidence,
    }


def _security_review(clauses, retrieve):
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
            },
            "evidence": evidence,
        }
    return _review_required()


# Narrow patterns for explicit terms. Silence alone never implies a refusal.
# Match the whole predicate, not the prefix of 않는다면, 없다는 or 한다고.
ASSERTION_END = r"(?!면|는|고|거나|더라도|며|지라도)"
AFTER_BALANCE = r"잔금(?:지급|납부)?(?:일)?(?:후|이후)(?:에도|에|도)?"
MAINTAIN = r"(?:그대로)?유지(?:하며|한다|하기로한다)"


KEEP = re.compile(
    rf"(?:{AFTER_BALANCE}{MAINTAIN}"
    r"|말소(?:하거나(?:감액|이전)할|할)의무(?:를지지(?:아니한다|않는다)|가없다)"
    r"|말소(?:를)?하지(?:않기로한다|않는다|아니한다)|말소조건없이계약한다)"
    + ASSERTION_END
)
MORTGAGE = re.compile(r"근저당(?:권)?")
TRUST = re.compile(r"신탁등기")
TIME_FIRST = re.compile(
    rf"{AFTER_BALANCE}(?:기존)?(?P<right>{MORTGAGE.pattern}|{TRUST.pattern})"
    rf"(?:을|를|은|는)?{MAINTAIN}{ASSERTION_END}"
)
NO_HELP = re.compile(
    r"(?:전세보증금반환보증|전세보증보험|보증보험)가입[^.!?。]{0,40}?"
    r"(?:협조(?:를)?(?:임대인에게)?(?:요구|요청)하지(?:않기로한다|않는다|아니한다)"
    r"|협조하지(?:않는다|않기로한다|아니한다)|협조할의무가없다)"
    + ASSERTION_END
)


def _keeps_right(text, right):
    for sentence in re.split(r"[.!?。]", text):
        # Ignore a quoted refusal when the contract explicitly deletes it.
        if re.search(r"(?:문구|특약|조항)(?:를|을)?(?:삭제|무효|적용하지)", sentence):
            continue
        match = right.search(sentence)
        if match and KEEP.search(sentence, match.end()):
            return True
        if any(right.fullmatch(m["right"]) for m in TIME_FIRST.finditer(sentence)):
            return True
    return False


def _example(description, label, text, sources):
    evidence = resolve_evidence(sources)
    if len(evidence) != len(sources):
        return _review_required(description)
    return {
        "status": "suggest_example", "description": description,
        "suggestion": {
            "label": label, "text": text,
            "notice": "협의용 예시예요. 원본과 실제 이행 가능성을 중개사 또는 법률 전문가와 확인하세요.",
        },
        "evidence": evidence,
    }


def review_extracted_clauses(special_terms, *, retrieve=None):
    """Return one card per detected issue, preserving the legacy priority."""
    clauses = _read_clauses(special_terms)
    if isinstance(clauses, dict):
        return [clauses]
    reviews = []
    if any(_mentions_return_deferral(text) for text in clauses):
        reviews.append(_return_review(retrieve))
    if any(TAX_DISCLOSURE_WAIVER.fullmatch(text) for text in clauses):
        reviews.append(_tax_review())
    if any(_keeps_right(text, MORTGAGE) for text in clauses):
        reviews.append(_example(
            "기존 근저당을 유지하거나 말소 의무를 두지 않는 표현이 있어요. 잔금 전에 말소 시점과 확인 방법을 협의하세요.",
            "기존 근저당 말소 확인 예시",
            "임대인과 임차인은 말소 대상 근저당권과 말소 기한을 서면으로 정하고, 잔금 지급 전에 등기부에서 말소 여부를 함께 확인한다.",
            {"incident:hug:unfulfilled-release": "HUG는 선순위 근저당 말소 약속이 지켜지지 않은 피해 사례를 소개해요."},
        ))
    if any(_keeps_right(text, TRUST) for text in clauses):
        reviews.append(_example(
            "신탁등기를 유지하는 표현이 있어요. 계약 상대방의 임대 권한과 신탁회사 동의 여부를 확인하세요.",
            "신탁등기 확인 예시",
            "계약 당사자는 잔금 지급 전에 신탁원부와 관련 서류를 통해 임대 권한과 신탁회사의 동의 여부를 함께 확인한다.",
            {"guide:hug:trust-consent": "HUG는 계약 상대방과 신탁회사의 동의를 확인하도록 안내해요."},
        ))
    if any(NO_HELP.search(text) for text in clauses):
        reviews.append(_example(
            "반환보증 가입에 필요한 협조를 제한하는 표현이 있어요. 신청에 필요한 서류를 보증기관에 먼저 확인하세요.",
            "반환보증 신청 협조 예시",
            "임대인은 임차인의 전세보증금반환보증 신청에 필요한 서류 제공에 협조한다. 가입 가능 여부는 보증기관에 별도로 확인한다.",
            {"guide:hug:guarantee-documents": "HUG는 반환보증 신청 절차와 제출서류를 안내해요. 협조 문구는 팀이 작성한 협의 예시예요."},
        ))
    if not reviews:
        reviews.append(_security_review(clauses, retrieve))
    elif _normalize(SHORT_CLAUSE) in clauses:
        reviews.append(_security_review([_normalize(SHORT_CLAUSE)], retrieve))
    return reviews


def review_extracted_clause(special_terms, *, retrieve=None):
    return review_extracted_clauses(special_terms, retrieve=retrieve)[0]


if __name__ == "__main__":
    analysis = json.loads(sys.stdin.buffer.read())
    report = review_extracted_clause(analysis.get("special_terms"))
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
