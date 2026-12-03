"""위험 신호마다 일반 사용자가 바로 알아듣는 한 문장(flags[].message).

12/3 교수님 컨설팅 피드백("법이 어려우니 결과 문장을 쉬운 말로")에 따라, 신호 카드 제목 밑에 보여 줄 문장을 만든다.
왜 위험한지만 한 문장으로 쓴다. 할 일은 화면(frontend labels.ts, report_cards.actions)에 따로 있어 넣지 않는다.
자세한 근거는 source에 그대로 두고 화면에서 '더 보기'로 보인다.

문장만 만든다. 등급·level·수치 기준에는 영향이 없다.
"""

from __future__ import annotations

from typing import Callable


def _pct(value) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return f"{round(value * 100):g}%"


def _count(value) -> str:
    return f"({value}건)" if type(value) is int and value > 0 else ""


def _jeonse(f: dict) -> str:
    pct = _pct(f.get("value"))
    head = f"보증금이 집값의 {pct}라서" if pct else "보증금이 집값에 비해 높아서"
    return f"{head}, 집이 경매로 넘어가면 보증금을 다 돌려받지 못할 수 있어요."


def _senior(f: dict) -> str:
    pct = _pct(f.get("value"))
    head = (f"집에 먼저 잡힌 빚과 내 보증금을 합치면 집값의 {pct}라서" if pct
            else "집에 먼저 잡힌 빚과 내 보증금을 합치면 집값에 가까워서")
    return f"{head}, 경매로 넘어가면 보증금을 다 돌려받지 못할 수 있어요."


def _inflation(f: dict) -> str:
    pct = _pct(f.get("value"))
    head = f"이 집 매매가가 같은 동네 비슷한 집보다 {pct} 비싸서" if pct else "이 집 매매가가 같은 동네 비슷한 집보다 비싸서"
    return f"{head}, 집값이 부풀려졌을 수 있어요."


def _restricted(f: dict) -> str:
    return f"집이 압류·가압류·경매 등으로 묶여 있어서{_count(f.get('value'))}, 계약하면 보증금을 지키기 어려울 수 있어요."


def _senior_unreadable(f: dict) -> str:
    v = f.get("value")
    what = f"먼저 잡힌 빚 {v}건의 금액" if type(v) is int and v > 0 else "먼저 잡힌 빚의 금액"
    return f"{what}을 읽지 못해, 실제 빚이 계산보다 많을 수 있어요."


def _strike(f: dict) -> str:
    v = f.get("value")
    what = f"사진에서 줄이 그어진 등기 {v}건은" if type(v) is int and v > 0 else "사진에서 줄이 그어진 등기는"
    return f"{what} 지워졌다는 기록이 없어, 아직 살아 있는 것으로 계산했어요."


def _outdated(f: dict) -> str:
    v = f.get("value")
    head = f"등기부를 뗀 지 {v}일이 지나" if type(v) is int and v >= 0 else "등기부를 뗀 지 오래돼"
    return f"{head}, 그사이 새 빚이나 압류가 생겼을 수 있어요."


MESSAGES: dict[str, Callable[[dict], str] | str] = {
    "JEONSE_RATIO_HIGH": _jeonse,
    "SENIOR_BURDEN_HIGH": _senior,
    "NO_BUILDING_TRADES": "같은 건물이 매매된 기록이 없어 집값을 확인할 수 없고, 새 건물이라면 집값이 부풀려졌을 수 있어요.",
    "PRICE_INFLATION_SUSPECTED": _inflation,
    "NON_RESIDENTIAL": "계약할 호실이 주택이 아니라 가게·사무실 용도(근린생활시설)라서, "
                       "전세보증보험 가입이나 전세대출이 어려울 수 있어요.",
    "UNIT_PURPOSE_CHECK_NEEDED": "건물에 가게·사무실 용도가 섞여 있는데, 계약할 호실이 주택 용도인지 확인하지 못했어요.",
    "VIOLATION_BUILDING_CHECK_NEEDED": "불법으로 늘리거나 고친 건물이면 전세대출·보증보험이 어려울 수 있는데, "
                                       "공공데이터로는 확인되지 않아요.",
    "OWNERSHIP_RESTRICTED": _restricted,
    "PROVISIONAL_REGISTRATION": "다른 사람이 이 집을 넘겨받기로 미리 기록해 둔 가등기가 있어, "
                                "집주인이 바뀌면 보증금을 돌려받지 못할 수 있어요.",
    "TRUST_REGISTERED": "이 집의 실제 소유자는 집주인이 아니라 신탁회사라서, "
                        "신탁회사 동의 없이 계약하면 보증금을 보호받지 못할 수 있어요.",
    "LEASE_RIGHT_REGISTERED": "이전 세입자가 보증금을 돌려받지 못해 남긴 기록(임차권등기)이 있어, "
                              "집주인이 보증금을 제때 돌려주지 못할 수 있어요.",
    "JEONSE_RIGHT_EXISTS": "다른 사람의 전세권이 남아 있어, 지우지 않으면 그 사람이 나보다 먼저 보증금을 돌려받아요.",
    "SENIOR_AMOUNT_UNREADABLE": _senior_unreadable,
    "LAND_RIGHT_CHECK_NEEDED": "땅에 대한 권리(대지권)가 안 보이거나 땅에 따로 잡힌 빚이 있을 수 있어, "
                               "경매 때 보증금을 덜 돌려받을 수 있어요.",
    "STRIKE_WITHOUT_CANCEL_ENTRY": _strike,
    "REGISTRY_OUTDATED": _outdated,
    "REGISTRY_ADDRESS_MISMATCH": "입력한 주소와 등기부 주소가 달라, 다른 집의 등기부일 수 있어요.",
    "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED": "다가구 같은 건물은 다른 세입자 보증금이 등기부에 나오지 않아, "
                                        "나보다 먼저 돌려받을 돈이 실제로 더 많을 수 있어요.",
    "TITLE_SECTION_CHECK_NEEDED": "등기부 사진에 건물 정보 쪽(표제부)이 없어, 입력한 주택 유형을 그대로 믿고 계산했어요.",
    "SPECIAL_TERMS_CHECK_NEEDED": "계약서의 특약(따로 정한 약속)을 읽지 못했을 뿐, 특약이 없다는 뜻은 아니에요.",
}


def flag_message(flag: dict) -> str | None:
    """신호 하나의 쉬운 한 문장. 신호를 만든 곳이 message를 이미 넣었으면 그대로 쓴다. 모르는 코드는 None."""
    if flag.get("message"):
        return flag["message"]
    m = MESSAGES.get(flag.get("code"))
    if m is None:
        return None
    return m(flag) if callable(m) else m


def add_messages(flags: list[dict]) -> list[dict]:
    """각 신호에 message를 붙인 새 목록 (원래 dict는 바꾸지 않음)."""
    return [dict(f, message=flag_message(f)) for f in flags]
