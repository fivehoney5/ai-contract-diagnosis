"""위험 등급 모듈의 기준값. 팀 합의 전 값([초안])은 모두 여기에서만 바꾼다.

docs/risk-rules.md 규칙표와 맞춘다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# 등급(grade)과 신호 level 값 (docs/analysis-result.md, [초안])
GRADE_SAFE = "안전"
GRADE_CAUTION = "주의"
GRADE_DANGER = "위험"
GRADE_HOLD = "판단보류"

LEVEL_SAFE = "안전"
LEVEL_CAUTION = "주의"
LEVEL_DANGER = "위험"
LEVEL_CHECK = "확인필요"

# level 높낮이. 확인필요는 등급에 반영하지 않으므로 가장 낮게 둔다.
LEVEL_RANK = {LEVEL_CHECK: 0, LEVEL_SAFE: 1, LEVEL_CAUTION: 2, LEVEL_DANGER: 3}

# 신호 코드
JEONSE_RATIO_HIGH = "JEONSE_RATIO_HIGH"
SENIOR_BURDEN_HIGH = "SENIOR_BURDEN_HIGH"
NO_BUILDING_TRADES = "NO_BUILDING_TRADES"
REGISTRY_ADDRESS_MISMATCH = "REGISTRY_ADDRESS_MISMATCH"
PRICE_INFLATION_SUSPECTED = "PRICE_INFLATION_SUSPECTED"
HIDDEN_SENIOR_CLAIM_CHECK_NEEDED = "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED"
SPECIAL_TERMS_CHECK_NEEDED = "SPECIAL_TERMS_CHECK_NEEDED"
NON_RESIDENTIAL = "NON_RESIDENTIAL"  # 임차할 호실이 근린생활시설 등 비주거로 확인됨 (HUG 반환보증 대상 아님)
UNIT_PURPOSE_CHECK_NEEDED = "UNIT_PURPOSE_CHECK_NEEDED"  # 호실 용도 확인 필요 (등급 영향 없음)


@dataclass(frozen=True)
class RiskConfig:
    # 전세가율(보증금/시세): caution 이상 주의, danger 초과 위험 (팀 확정 2026-11-27)
    jeonse_caution: float = 0.7
    jeonse_danger: float = 0.8
    # 선순위 부담률((선순위+보증금)/시세): 같은 구간 (팀 확정 2026-11-27, 기준표 초안 0.6/0.7 대신 0.7/0.8)
    senior_caution: float = 0.7
    senior_danger: float = 0.8

    # 시세 신뢰도가 이 값이면 시세 영역(가격) 신호만 주의까지만 반영하고, 가격 카드에 low_confidence_label을 붙인다 (팀 합의 2026-11-27)
    low_confidence: str = "낮음"
    low_confidence_label: str = "추정 시세 기준 · 신뢰도 낮음"
    # PRICE_INFLATION_SUSPECTED는 팀 합의 2026-12-02로 확인필요(등급 영향 없음)라 낮출 대상이 아님
    price_area_codes: frozenset = field(default_factory=lambda: frozenset({
        JEONSE_RATIO_HIGH, SENIOR_BURDEN_HIGH, NO_BUILDING_TRADES,
    }))

    # 판단보류: 이 부분이 실패(또는 미제출)했고 위험 신호가 없으면 등급을 판단보류로 둔다 [초안]
    #   price    : 시세를 못 구해 비율 계산 불가 (analysis-result.md 초안 규칙)
    #   registry : 등기부를 못 읽음 (선순위·권리 제한을 알 수 없음)
    hold_parts: frozenset = field(default_factory=lambda: frozenset({"price", "registry"}))
    # 특약 추출 실패는 특약 부분만 판단보류로 두고 전체 등급에는 반영하지 않음 (팀 합의 2026-11-27).
    # 대신 신호 목록에 SPECIAL_TERMS_CHECK_NEEDED(확인필요)를 넣어 전체 요약에 "특약 확인 필요"가 보이게 한다
    special_terms_failure_holds_grade: bool = False
    # 시세·등기부가 ok여도 선순위 부담률을 계산하지 못하면(선순위 금액을 못 읽음 등) 판단보류
    hold_when_senior_ratio_missing: bool = True

    # 비율이 이 값 이상이면 시세 신뢰도가 낮아도 위험을 낮추지 않음 (깡통전세 기준, 팀 합의 2026-11-27)
    no_cap_ratio: float = 1.0
    no_cap_codes: frozenset = field(default_factory=lambda: frozenset({JEONSE_RATIO_HIGH, SENIOR_BURDEN_HIGH}))

    # 입력 주소와 등기부 주소가 다르면 위험 신호가 있어도 판단보류 (다른 집 등기부일 수 있음) [초안]
    address_mismatch_holds_grade: bool = True

    # 다가구 등 비집합건물(HIDDEN_SENIOR_CLAIM_CHECK_NEEDED): 다른 세대 보증금이 등기부에 없어 선순위가 실제보다 적을 수 있음.
    # 팀 합의 2026-11-27: "최소 주의" 대신 "다른 세대의 선순위 보증금 확인 필요"로 안내하고,
    # 그 금액(other_tenant_deposits)을 모르면 판단보류 (선순위 금액을 모르면 판단보류 규칙과 같음)
    hold_when_hidden_senior_unknown: bool = True

    # 등급 하한: 이 신호가 있으면 등급이 안전이어도 이 등급까지 올린다. 지금은 비어 있음 (예전 다가구 최소 주의)
    grade_floor: dict = field(default_factory=dict)

    # 이 신호가 있으면 위험 신호가 없을 때 등급을 주의로 둔다. 데이터가 빠져도 판단보류로 두지 않는다
    # (판단보류는 데이터 부족 뜻이라 "근린생활시설로 확인됨"과 헷갈리지 않게, 팀 합의 2026-12-02)
    confirmed_caution_codes: frozenset = field(default_factory=lambda: frozenset({NON_RESIDENTIAL}))


DEFAULT_CONFIG = RiskConfig()


def _pct(x: float) -> str:
    return f"{round(x * 100):g}%"


# 서울시 '내 손안에 서울' 「전세 사기 피하는 법…계약 전 꼭 확인해야 할 8가지」(2023.05.17)
# https://mediahub.seoul.go.kr/archives/2007948 "전세가율 = 전세가격 / 매매가격, 80% 초과 시 위험!"
SEOUL_JEONSE_DANGER = 0.8
# 서울시 청년 안내서 「전세 계약, 두렵지 않아요 – 전세 사기 예방 A to Z」 전자책 https://ebook.seoul.go.kr/Viewer/housing
# 뷰어 11쪽 "전세가율이 70%를 넘지 않는 것이 안전한 보증금 수준이라 할 수 있습니다", 21쪽 "전세가율(보증금/주택 가격) 70% 이하인지 확인".
# 원문은 "70% 이하 안전"이라 정확히 70%를 주의로 보는 경계(이상/초과)만 팀 선택
SEOUL_JEONSE_CAUTION = 0.7


def jeonse_source(cfg: RiskConfig) -> str:
    band = (f"국토교통부 실거래가 기반 전세가율 보증금/추정 시세, {_pct(cfg.jeonse_caution)} 이상 주의 / "
            f"{_pct(cfg.jeonse_danger)} 초과 위험")
    if cfg.jeonse_danger != SEOUL_JEONSE_DANGER:
        return f"{band} (팀 기준)"
    if cfg.jeonse_caution == SEOUL_JEONSE_CAUTION:
        return f"{band} (70%는 서울시 「전세 사기 예방 A to Z」, 80% 초과 위험은 서울시 '내 손안에 서울' 안내)"
    return (f"{band} ({_pct(cfg.jeonse_caution)} 이상 주의는 팀 기준, "
            f"{_pct(cfg.jeonse_danger)} 초과 위험은 서울시 안내)")


# HUG 전세보증금반환보증 보증료의 부채비율((선순위 채권금액+전세보증금)/주택가액) 구간 경계: 70% 이하 / 80% 이하 / 80% 초과.
# 출처: 서울주거포털 HUG 전세보증금반환보증 안내 https://housing.seoul.go.kr/site/main/content/sh01_060400 (보증료 항목)
# 80%는 HUG 등기부 확인 안내의 "선순위+보증금 80% 이하 안전"과도 같다. 구간이 이 두 값일 때만 HUG를 출처로 적는다
HUG_FEE_BANDS = (0.7, 0.8)
HUG_SAFE_LIMIT = 0.8


def senior_source(cfg: RiskConfig) -> str:
    # docs/examples/analysis-result-ok.json 문구와 같음 (팀 합의 2026-12-02: 70%도 "팀 기준" 대신 HUG 보증료 구간으로 표기)
    band = f"(선순위+보증금)/주택가격, {_pct(cfg.senior_caution)} 이상 주의 / {_pct(cfg.senior_danger)} 초과 위험"
    if (cfg.senior_caution, cfg.senior_danger) == HUG_FEE_BANDS:
        # 화면 신호 카드에 그대로 보이므로 짧게 쓴다. "위험 경고 기준이 아니라 보증료 구간"이라는 단서와
        # 80%가 HUG 등기부 확인 안내 기준이기도 하다는 점은 docs/risk-rules.md에만 둔다 (PR #44 리뷰 반영)
        return f"{band} (70%·80%는 HUG 반환보증 보증료 구간 경계)"
    return f"{band} (팀 기준)"
