"""특약 구역 텍스트의 개인정보를 가린다. AI 모듈·화면에는 가린 텍스트만 넘긴다.

가리는 것:
    - 주민등록번호·외국인등록번호 (앞 6자리-뒤 7자리)  -> ******-*******
    - 전화번호 (휴대폰, 지역번호)                      -> ***-****-****
    - 계좌번호처럼 보이는 숫자 묶음 (하이픈으로 나뉜 숫자 10자리 이상) -> [계좌번호]
    - 전자우편                                         -> [전자우편]
    - 계약서 당사자란(성명 칸)에서 읽은 이름이 특약에 나오면 -> ***

당사자란에 없는 이름(특약에만 처음 나오는 사람 이름)은 알아볼 방법이 없어 가리지 못한다 [한계].
금액(360,000,000원), 날짜(2027.1.29, 2027-01-29), 조항 번호는 건드리지 않는다.
주소는 화면·서버용 텍스트에서는 가리지 않고, 외부 LLM에 넘길 때 external_llm_terms()에서 상세 주소만 가린다 (팀 합의).

masked는 "마스킹 처리를 했다"는 뜻일 뿐 개인정보가 하나도 없다는 보장이 아니다.
외부 LLM 전송 여부는 external_send_allowed로 따로 판단한다 (PR #11 리뷰 반영):
    - 실제 계약서는 기본 차단 (is_demo_data=False). OCR이 붙여 읽은 이름 등 규칙으로 못 잡는 개인정보가 있을 수 있음
    - 시연용 가상 계약서(is_demo_data=True)도 가린 뒤 주소나 이름으로 보이는 글자가 남으면 차단
남은 것의 종류는 masking.residual_risks, 차단 이유는 masking.external_send_blocked_by에 적는다.
"""

from __future__ import annotations

import re

RRN_RE = re.compile(r"(?<!\d)\d{6}\s*-\s*[1-8]\d{6}(?!\d)")
PHONE_RE = re.compile(r"(?<!\d)(?:01[016789]|0[2-6][0-9]?|070)\s*[-.)]\s*\d{3,4}\s*[-.]\s*\d{4}(?!\d)")
PHONE_PLAIN_RE = re.compile(r"(?<!\d)01[016789]\d{7,8}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ACCOUNT_RE = re.compile(r"(?<![\d-])\d{2,6}(?:-\d{2,8}){2,3}(?![\d-])")
DATE_RE = re.compile(r"^(19|20)\d{2}-\d{1,2}-\d{1,2}$")

# 당사자란 "성 명 김가람" / "성명: 김가람" / "대 표 박중개"
NAME_FIELD_RE = re.compile(r"(?:성\s*명|대\s*표)\s*[:：]?\s*([가-힣]{2,4})(?![가-힣])")
NOT_NAMES = {"서명", "날인", "주소", "전화", "주민", "등록번호", "또는", "및", "임대인", "임차인", "대리인", "성명"}


def party_names(texts: list[str]) -> list[str]:
    """계약서 전체 줄에서 당사자·중개사 이름을 모은다."""
    names = set()
    for t in texts:
        for m in NAME_FIELD_RE.finditer(t):
            name = m.group(1)
            if name not in NOT_NAMES and not name.startswith(("서명", "주민", "전화")):
                names.add(name)
    return sorted(names, key=lambda n: (-len(n), n))  # 긴 이름부터 가림


# 상세 주소 (외부 LLM에 넘기는 텍스트에서만 가린다. 팀 합의). 시·도, 시·군·구, 동 이름은 남긴다
# 숫자 뒤에 단위가 붙으면 주소 번호가 아님 ("보증금으로 1,000만원"), 날짜·금액처럼 . , 뒤 숫자가 이어져도 아님
_NOT_ADDR_NO = (r"(?![\d,.]*\s*(?:원|개|년|월|일|%|만|천|억|회|명|대(?!지)|층|평|㎡|시|분|건(?!물)|번째|점|인|단지|m|km|미터|차|기|주(?!택|소)))"
                r"(?!\d*[.,]\d)(?!\s*번?길)(?!번?로\s*\d)(?!가(?:\s|$))")  # 마들로12길, 종로1가의 숫자는 이름
DETAIL_ADDRESS_RES = (
    # 동·호수: 101동 707호
    (re.compile(r"(?<!\d)\d{1,4}\s*동\s*\d{1,5}\s*호(?!선)"), lambda m: "[동·호수]"),
    # 호수만: 707호, 1203호 (제1호 같은 조항 번호, 1호선은 아님)
    (re.compile(r"(?<![\d제])\d{3,4}\s*호(?![선\d])"), lambda m: "[호수]"),
    # 지번: 상계동 123-4번지, 상계동 산12번지, 상계동 123-4, 상계동 720 (숫자 하나만 있어도). "3일", "1층"처럼 단위가 붙으면 아님
    (re.compile(r"((?<![가-힣])[가-힣]{1,6}\d?(?:동|리|가))\s*(?:산\s*)?\d+(?:-\d+)?\s*번지"), lambda m: m.group(1) + " [번지]"),
    (re.compile(r"((?<![가-힣])(?:[가-힣]{1,6}(?:동|리)|[가-힣]{1,5}\d가))\s+(?:산\s*)?\d{1,5}(?:-\d+)?(?![\d-])" + _NOT_ADDR_NO),
     lambda m: m.group(1) + " [번지]"),
    # 도로명 건물번호: 동일로 1414, 마들로12길 34-5. "기준으로 2027.1.29"처럼 조사 "으로"는 도로명이 아님
    (re.compile(r"([가-힣]{1,10}(?:로|길)(?:\s*\d+(?:번)?(?:로|길))?)\s*\d+(?:-\d+)?(?![\d-])" + _NOT_ADDR_NO),
     lambda m: m.group(0) if m.group(1).endswith("으로") else m.group(1) + " [번호]"),
)


def mask_address(text: str | None, counts: dict | None = None) -> str | None:
    """상세 주소(동·호수, 번지, 도로명 건물번호)를 가린다. 외부 LLM에 넘기는 특약 텍스트에만 쓴다.

    시세 조회·등기부 주소 대조는 서버 안에서 원본 주소를 그대로 쓰므로 여기서 가리지 않는다 (팀 합의).
    """
    if not text:
        return text
    for pattern, repl in DETAIL_ADDRESS_RES:
        def f(m, repl=repl):
            out = repl(m)
            if counts is not None and out != m.group(0):
                counts["address"] = counts.get("address", 0) + 1
            return out
        text = pattern.sub(f, text)
    return text


# 역할 이름 뒤에 띄어 쓴 2-4글자 + 조사 (예: "임차인 이하늘은"). OCR이 붙여 쓴 "임대인은임차인에게"는 잡지 않는다
ROLE_NAME_RE = re.compile(
    r"(?:임대인|임차인|대리인|소유자|중개사|보증인|매도인|매수인)(?:\s+|\s*[:(]\s*)([가-힣]{2,4}?)"
    r"(?=\s*(?:은|는|이|가|의|에게|께|님|씨|\)|,|$))")
NOT_PERSON = {"본인", "모두", "각각", "소유", "명의", "부담", "측", "쌍방", "전원", "상호", "본인은", "변경", "동의", "서명",
              "날인", "주소", "연락처", "또는", "및", "등", "모두가", "각자", "책임", "요청", "통지", "부담으로", "사정", "과실", "귀책", "의무", "권리", "보증금"}


def residual_risks(text: str | None) -> list[str]:
    """가린 텍스트에 남은 상세 주소·이름 의심 문구의 종류. 비어 있으면 외부 전송 가능."""
    if not text:
        return []
    risks = []
    if mask_address(text) != text:  # 상세 주소가 남음 (시·군·구까지는 위험으로 보지 않음)
        risks.append("ADDRESS")
    if any(m.group(1) not in NOT_PERSON and m.group(1) != "***" for m in ROLE_NAME_RE.finditer(text)):
        risks.append("POSSIBLE_NAME")
    return risks


def _mask_account(m: re.Match) -> str:
    s = m.group(0)
    if DATE_RE.match(s) or sum(ch.isdigit() for ch in s) < 10:
        return s
    return "[계좌번호]"


def mask_text(text: str | None, names: list[str], counts: dict) -> str | None:
    if not text:
        return text

    def sub(pattern, repl, s, key):
        def f(m):
            out = repl(m) if callable(repl) else repl
            if out != m.group(0):
                counts[key] = counts.get(key, 0) + 1
            return out
        return pattern.sub(f, s)

    text = sub(RRN_RE, "******-*******", text, "resident_no")
    text = sub(EMAIL_RE, "[전자우편]", text, "email")
    text = sub(PHONE_RE, "***-****-****", text, "phone")
    text = sub(PHONE_PLAIN_RE, "***-****-****", text, "phone")
    text = sub(ACCOUNT_RE, _mask_account, text, "account")
    for name in names:
        text = sub(re.compile(re.escape(name)), "***", text, "name")
    return text


def mask_special_terms(result: dict, all_texts: list[str], *, is_demo_data: bool = False) -> dict:
    """analyze_contract 결과(성공)의 텍스트 칸을 모두 가리고 masked=True로 바꾼다.

    is_demo_data: 시연용 가상 계약서일 때만 True. 실제 계약서(기본값)는 남은 위험이 없어도 외부 전송을 막는다.
    OCR이 "임차인홍길동은"처럼 붙여 읽은 이름은 글자 규칙으로 다 잡을 수 없기 때문 (PR #11 리뷰, 팀 합의 필요).
    """
    names = party_names(all_texts)
    counts: dict = {}
    out = dict(result)
    out["section_text"] = mask_text(result.get("section_text"), names, counts)
    out["custom_terms_text"] = mask_text(result.get("custom_terms_text"), names, {})
    out["base_terms"] = [
        {**t, "text": mask_text(t["text"], names, {}), "note": mask_text(t.get("note"), names, {})}
        for t in result.get("base_terms", [])
    ]
    out["custom_terms"] = [{**t, "text": mask_text(t["text"], names, {})} for t in result.get("custom_terms", [])]
    out["masked"] = True
    # 외부로 보낼 때는 상세 주소까지 가리므로, 남은 위험도 주소를 가린 텍스트로 본다
    address_counts: dict = {}
    risks = residual_risks(mask_address(out["section_text"], address_counts))
    # 외부 LLM 전송은 시연용 가상 데이터이고 남은 위험이 없을 때만 허용. AI 모듈은 masked가 아니라 이 값을 본다
    if not is_demo_data:
        blocked_by = "REAL_DOCUMENT"  # 실제 계약서는 기본 차단
    elif risks:
        blocked_by = "RESIDUAL_RISK"
    else:
        blocked_by = None
    out["masking"] = {"counts": counts, "party_names_found": len(names), "residual_risks": risks,
                      "external_address_masked": address_counts.get("address", 0),
                      "is_demo_data": is_demo_data, "external_send_blocked_by": blocked_by}
    out["external_send_allowed"] = blocked_by is None
    return out


def external_llm_terms(special_terms: dict | None) -> dict | None:
    """외부 LLM에 넘길 특약 텍스트. 보내면 안 되면 None.

    special_terms: analyze_contract() 결과나 grade() 결과의 special_terms 칸.
    external_send_allowed가 True일 때만 돌려주고, 상세 주소(동·호수, 번지, 도로명 건물번호)를 가린다.
    화면·서버 안에서 쓰는 section_text는 주소를 그대로 둔다. 프롬프트는 AI 모듈이 만든다.
    돌려주는 모양: {"section_text": str, "custom_terms": [{"no", "text"}], "custom_terms_text": str|None}
    """
    st = special_terms or {}
    if not st.get("external_send_allowed") or st.get("extraction_status") != "ok" or not st.get("section_text"):
        return None
    out = {
        "section_text": mask_address(st["section_text"]),
        "custom_terms": [{"no": t.get("no"), "text": mask_address(t.get("text"))} for t in st.get("custom_terms") or []],
        "custom_terms_text": mask_address(st.get("custom_terms_text")),
    }
    # 한 번 더 확인: 가린 뒤에도 주소·이름이 남으면 보내지 않는다
    if any(residual_risks(t) for t in (out["section_text"], out["custom_terms_text"])):
        return None
    return out
