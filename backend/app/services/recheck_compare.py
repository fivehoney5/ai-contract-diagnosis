"""등기부 재확인 비교. 처음 분석 결과와, 새로 뗀 등기부로 다시 분석한 결과를 비교합니다.

잔금 직전에 근저당·가압류가 새로 생기거나 선순위가 늘었는지 알려 주는 것이 목적입니다.
등기부 원본이나 권리 목록은 따로 저장하지 않고, 이미 저장된 두 분석 결과(등급, 선순위 요약, 위험 신호)만 비교합니다.
"""

from typing import Any

# 화면 문구와 같은 짧은 이름 (frontend/src/utils/labels.ts). 없는 코드는 코드 이름을 그대로 씁니다
FLAG_TITLES = {
    "OWNERSHIP_RESTRICTED": "압류·가압류·가처분·경매개시결정",
    "PROVISIONAL_REGISTRATION": "가등기",
    "TRUST_REGISTERED": "신탁등기",
    "LEASE_RIGHT_REGISTERED": "임차권등기",
    "JEONSE_RIGHT_EXISTS": "전세권",
    "SENIOR_BURDEN_HIGH": "선순위 부담률 높음",
    "JEONSE_RATIO_HIGH": "전세가율 높음",
    "SENIOR_AMOUNT_UNREADABLE": "선순위 금액을 읽지 못한 등기",
    "STRIKE_WITHOUT_CANCEL_ENTRY": "취소선만 있고 말소 등기가 없는 줄",
    "REGISTRY_OUTDATED": "등기부 발급일이 오래됨",
    "REGISTRY_ADDRESS_MISMATCH": "입력 주소와 등기부 주소가 다름",
    "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED": "다른 세대 선순위 보증금 확인 필요",
    "LAND_RIGHT_CHECK_NEEDED": "대지권·토지 별도등기 확인 필요",
}
COUNT_LABELS = {"mortgage": "근저당", "hypothec": "저당권", "jeonse_right": "전세권", "lease_right": "임차권"}
# value가 건수인 등기부 신호. 이미 있던 신호도 건수가 늘면 새 권리가 생긴 것
COUNT_FLAGS = ("OWNERSHIP_RESTRICTED", "PROVISIONAL_REGISTRATION", "TRUST_REGISTERED", "JEONSE_RIGHT_EXISTS",
               "LEASE_RIGHT_REGISTERED")
ADDRESS_MISMATCH = "REGISTRY_ADDRESS_MISMATCH"
GRADE_ORDER = {"안전": 0, "주의": 1, "위험": 2}  # 판단보류는 순서 밖


def compare_results(before: dict, after: dict) -> dict[str, Any]:
    """두 분석 결과(result)를 비교합니다.

    status: compared / no_baseline(처음 등기부 없음) / failed(새 등기부를 못 읽음)
            / address_mismatch(새 등기부 주소가 입력 주소와 달라 다른 집일 수 있음)
    """
    grade = {"before": before.get("grade"), "after": after.get("grade")}
    if _registry_status(before) != "ok":
        return {"status": "no_baseline", "changed": None, "alert": None, "grade": grade,
                "summary": ["처음 분석에 읽은 등기부가 없어 비교하지 못했습니다. 새 등기부 기준 결과만 확인해 주세요."]}
    if _registry_status(after) != "ok":
        return {"status": "failed", "changed": None, "alert": None, "grade": grade,
                "summary": ["새로 올린 등기부를 읽지 못해 비교하지 못했습니다. 더 선명한 사진이나 PDF 원본을 올려 주세요."]}
    if _has_flag(after, ADDRESS_MISMATCH) and not _has_flag(before, ADDRESS_MISMATCH):
        return {"status": "address_mismatch", "changed": None, "alert": None, "grade": grade,
                "summary": ["새로 올린 등기부의 주소가 입력한 주소와 달라요. 다른 집 등기부일 수 있어 비교하지 않았습니다. "
                            "같은 집 등기부인지 확인하고 다시 올려 주세요."]}

    reg_b, reg_a = before.get("registry_summary") or {}, after.get("registry_summary") or {}
    senior = {"before": reg_b.get("senior_amount_total"), "after": reg_a.get("senior_amount_total")}
    counts_b, counts_a = reg_b.get("senior_counts") or {}, reg_a.get("senior_counts") or {}
    counts_changed = {
        k: {"before": counts_b.get(k, 0), "after": counts_a.get(k, 0)}
        for k in sorted(set(counts_b) | set(counts_a))
        if counts_b.get(k, 0) != counts_a.get(k, 0)
    }
    ratio = {"before": (before.get("price_card") or {}).get("senior_burden_ratio"),
             "after": (after.get("price_card") or {}).get("senior_burden_ratio")}

    flags_b = {f["code"]: f for f in before.get("flags") or []}
    flags_a = {f["code"]: f for f in after.get("flags") or []}
    flags_added = [_flag_view(f) for code, f in flags_a.items() if code not in flags_b]
    flags_removed = [_flag_view(f) for code, f in flags_b.items() if code not in flags_a]
    flags_increased = [
        {**_flag_view(flags_a[code]), "before": flags_b[code].get("value"), "after": flags_a[code].get("value")}
        for code in COUNT_FLAGS
        if code in flags_a and code in flags_b and _num(flags_a[code].get("value")) > _num(flags_b[code].get("value"))
    ]

    owner = {k: {"before": reg_b.get(k), "after": reg_a.get(k)}
             for k in ("ownership_transfer_count", "last_ownership_date")}
    # 처음 결과에 칸이 없으면(이 기능 전에 한 분석) 소유자 변경은 판단하지 않습니다
    owner_changed = owner["ownership_transfer_count"]["before"] is not None and (
        _num(owner["ownership_transfer_count"]["after"]) > _num(owner["ownership_transfer_count"]["before"])
        or owner["last_ownership_date"]["after"] != owner["last_ownership_date"]["before"])

    senior_up = None not in senior.values() and senior["after"] > senior["before"]
    count_up = any(v["after"] > v["before"] for v in counts_changed.values())
    grade_worse = (grade["before"] in GRADE_ORDER and grade["after"] in GRADE_ORDER
                   and GRADE_ORDER[grade["after"]] > GRADE_ORDER[grade["before"]])
    new_warning = any(f["level"] in ("위험", "주의") for f in flags_added)
    changed = bool(counts_changed or flags_added or flags_removed or flags_increased or owner_changed
                   or senior["before"] != senior["after"] or grade["before"] != grade["after"])
    alert = bool(senior_up or count_up or new_warning or grade_worse or flags_increased or owner_changed)

    summary: list[str] = []
    if owner_changed:
        summary.append(f"소유자가 바뀌었어요 (마지막 소유권 접수일 {owner['last_ownership_date']['before'] or '알 수 없음'} → "
                       f"{owner['last_ownership_date']['after'] or '알 수 없음'}). 계약한 임대인과 지금 소유자가 같은지 확인하세요.")
    if grade["before"] != grade["after"]:
        summary.append(f"등급: {grade['before']} → {grade['after']}")
    if senior["before"] != senior["after"]:
        summary.append(f"선순위 합계: {_won(senior['before'])} → {_won(senior['after'])}")
    for k, v in counts_changed.items():
        summary.append(f"{COUNT_LABELS.get(k, k)}: {v['before']}건 → {v['after']}건")
    for f in flags_added:
        summary.append(f"새 신호: {f['title']} ({f['level']})")
    for f in flags_increased:
        summary.append(f"늘어난 신호: {f['title']} {f['before']}건 → {f['after']}건")
    for f in flags_removed:
        summary.append(f"사라진 신호: {f['title']}")
    if not changed:
        summary.append("처음 분석과 비교해 등급·선순위·위험 신호가 바뀌지 않았습니다.")
    elif alert:
        summary.append("잔금을 보내기 전에 바뀐 내용을 최신 등기부 원본에서 확인하세요.")
        if senior_up or count_up:
            summary.append("내 보증금보다 먼저 배당받는 권리가 늘면 보증금 회수가 어려워질 수 있어요. "
                           "을구에서 권리의 접수일과 금액을 확인하고 내 보증금 순위를 중개사나 법률 전문가와 확인하세요.")
        changed_codes = {f["code"] for f in flags_added + flags_increased}
        if "OWNERSHIP_RESTRICTED" in changed_codes:
            summary.append("압류 등이 새로 생기면 보증금 회수에 영향을 줄 수 있어요. "
                           "갑구에서 어떤 등기가 추가됐는지 확인하고 잔금 전에 대응 방법을 상담하세요.")
        if "TRUST_REGISTERED" in changed_codes:
            summary.append("신탁등기가 생기면 계약 상대방의 임대 권한을 다시 확인해야 해요. "
                           "갑구와 신탁원부를 확인하고 신탁회사 동의가 필요한지 확인하세요.")
    if owner["ownership_transfer_count"]["before"] is None:
        # 소유자 비교 칸이 생기기 전에 저장된 분석: "바뀐 것 없음"이 소유자까지 확인한 뜻으로 읽히지 않게 따로 알림
        summary.append("처음 분석에는 소유자 정보가 없어 소유자 변경은 확인하지 못했어요. "
                       "새 등기부 갑구에서 소유자가 계약한 임대인과 같은지 직접 확인하세요.")

    return {
        "status": "compared",
        "changed": changed,
        "alert": alert,
        "grade": grade,
        "senior_amount_total": senior,
        "senior_burden_ratio": ratio,
        "senior_counts_changed": counts_changed,
        "flags_added": flags_added,
        "flags_removed": flags_removed,
        "flags_increased": flags_increased,
        "ownership": {**owner, "changed": owner_changed},
        "summary": summary,
    }


def _registry_status(result: dict) -> str | None:
    for item in (result.get("data_status") or {}).get("items") or []:
        if item.get("part") == "registry":
            return item.get("status")
    return None


def _has_flag(result: dict, code: str) -> bool:
    return any(f.get("code") == code for f in result.get("flags") or [])


def _num(value: Any) -> float:
    return value if isinstance(value, (int, float)) else 0


def _flag_view(f: dict) -> dict:
    return {"code": f["code"], "level": f.get("level"), "title": FLAG_TITLES.get(f["code"], f["code"])}


def _won(amount: int | None) -> str:
    return "알 수 없음" if amount is None else f"{amount:,}원"
