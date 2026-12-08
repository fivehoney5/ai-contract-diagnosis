"""시세 추정 결과를 팀 분석 결과 형식(docs/analysis-result.md)의 조각으로 바꾼다.

돌려주는 조각:
    - data_status_item : data_status.items[]에 들어갈 price 부분 상태
    - property         : property에 들어갈 값 중 시세 모듈이 아는 것 (주소 키, 주택 유형, 면적, 건축년도)
    - price_card       : 가격 카드 (보증금, 선순위 사용액, 시세, 표본수, 방식, 기준일, 비율 등)
    - flags            : 시세·건물에서 나온 신호 (code, level, value, threshold, source)
    - detail           : 내부 추정 결과 전체 (세부 이유 코드, 근거 거래, notes). 화면에는 쓰지 않고 확인용

금액은 원 단위 정수, 비율은 0-1 소수(소수점 4자리)이고, 계산할 수 없으면 None(JSON null)이다.
등급(grade)과 선순위 비율 신호(SENIOR_BURDEN_HIGH 등)는 위험 점수 모듈에서 정한다.
"""

from __future__ import annotations

import logging
from datetime import date

from .building_register import (
    CHECK_UNIT_PURPOSE,
    CHECK_VIOLATION,
    FLAG_NON_RESIDENTIAL,
    UNIT_CHECK_AMBIGUOUS_HO,
    parse_jibun,
)
from .estimator import (
    BUILD_YEAR_UNKNOWN,
    BUILDING_NOT_IDENTIFIED,
    INFLATION_THRESHOLD,
    INFLATION_WARNING,
    INSUFFICIENT_SAMPLES,
    NEW_BUILDING_YEARS,
    NO_BUILDING_TRADES,
    NO_TRADES_IN_DONG,
    NO_TRADES_IN_REGION,
    ONLY_BULK_TRADES,
    PriceEstimate,
    _period,
    calc_jeonse_ratio,
    estimate_price,
    is_jibun,
)
from ..api_cache import cache_saved_at, summarize_events, track_cache_usage
from .rtms_client import RTMSApiError, RTMSParseError, normalize_type, type_label

# 팀 공통 실패 코드 (docs/analysis-result.md의 data_status.items[].reason_code)
ADDRESS_NOT_FOUND = "ADDRESS_NOT_FOUND"
NO_TRADES = "NO_TRADES"
API_UNAVAILABLE = "API_UNAVAILABLE"
PARSE_FAILED = "PARSE_FAILED"

# 시세 모듈 세부 이유 코드 -> 팀 공통 실패 코드 (임시, 팀 확인 필요)
REASON_CODE_MAP = {
    NO_TRADES_IN_REGION: NO_TRADES,
    NO_TRADES_IN_DONG: NO_TRADES,
    ONLY_BULK_TRADES: NO_TRADES,
    INSUFFICIENT_SAMPLES: NO_TRADES,
    NO_BUILDING_TRADES: NO_TRADES,
    BUILD_YEAR_UNKNOWN: NO_TRADES,
    BUILDING_NOT_IDENTIFIED: ADDRESS_NOT_FOUND,
}

CONFIDENCE_KO = {"high": "높음", "medium": "중간", "low": "낮음"}

# 신호 level (팀 합의 2026-12-02)
# PRICE_INFLATION_SUSPECTED는 주의 -> 확인필요(등급 영향 없음). 30%는 공식 수치 근거가 없어 안내를 띄우는 팀 기준
# NON_RESIDENTIAL은 주의 확정 (임차할 호실이 근린생활시설 등으로 확인되면 최소 주의, 판단보류로 두지 않음)
LEVEL_CAUTION = "주의"
LEVEL_CHECK = "확인필요"

log = logging.getLogger(__name__)

# 실거래가 조회 실패 시 사용자에게 보여 줄 문장 (원문 오류 코드는 reason_detail과 로그에만)
PRICE_API_UNAVAILABLE_MSG = "실거래가 서비스에 잠시 연결하지 못했어요. 잠시 후 다시 시도해 주세요."
PRICE_PARSE_FAILED_MSG = "실거래가 정보를 받지 못했어요. 잠시 후 다시 시도해 주세요."

VIOLATION_SOURCE = "공공데이터 건축물대장 API에 위반건축물 항목 없음, 건축물대장 열람본 확인 필요"

# 근린생활시설 안내 (팀 합의 2026-12-02). 근거: 서울주거포털 HUG 전세보증금반환보증 안내
# https://housing.seoul.go.kr/site/main/content/sh01_060400 "근린생활시설 등은 보증대상 주택이 아닙니다"
HUG_EXCLUDED_NOTICE = "HUG 전세보증금반환보증 대상에서 제외되는 용도예요 (근린생활시설 등 주거용이 아님)."
HUG_EXCLUDED_BASIS = "HUG 전세보증금반환보증 안내 \"근린생활시설 등은 보증대상 주택이 아닙니다\" (서울주거포털)"
UNIT_PURPOSE_NOTICE = "호실 용도 확인 필요."


def unit_purpose_source(est: PriceEstimate | None) -> str:
    """호실 용도 확인 필요 안내 문구. 같은 호수가 여러 동이면 동을 넣으라고, 그 밖에는 건축물대장에서 호실 용도를 보라고 안내."""
    info = est.building_info if est is not None else None
    if info is not None and info.unit_check_reason == UNIT_CHECK_AMBIGUOUS_HO:
        why = "같은 호수가 여러 동에 있고 용도가 달라 계약서의 동 확인 필요"
    elif info is not None and info.is_collective:
        why = "건물에 근린생활시설 등 주거용이 아닌 부분이 있어 집합건물 전유부에서 계약할 호실의 용도 확인 필요"
    else:
        why = "건물에 근린생활시설 등 주거용이 아닌 부분이 있어 건축물대장(집합건물이면 전유부)에서 계약할 호실의 용도 확인 필요"
    return (f"{UNIT_PURPOSE_NOTICE} 공공데이터 건축물대장 API ({why}). "
            "근린생활시설이면 HUG 전세보증금반환보증 대상이 아님")


INFLATION_NOTICE = "주변 시세보다 높아요. 감정평가나 주변 시세를 확인하세요."


def inflation_source(label: str, threshold: float) -> str:
    """신축 부풀림 의심 안내 문구. 앞 문장은 화면 안내, 괄호 안은 근거."""
    return (f"{INFLATION_NOTICE} 국토교통부 {label} 매매 실거래가 (준공 {NEW_BUILDING_YEARS}년 이내 신축의 ㎡당 가격이 같은 동 비슷한 "
            f"면적·연식 거래의 ㎡당 중앙값보다 {round(threshold * 100):g}% 넘게 높음. {NEW_BUILDING_YEARS}년과 "
            f"{round(threshold * 100):g}%는 공식 수치가 아니라 안내를 띄우는 팀 기준), 신축 빌라 시세 부풀림은 국토교통부·서울시가 밝힌 전세사기 유형 "
            "(찾기쉬운 생활법령정보 백문백답 \"전세사기피해의 유형\")")


def map_reason_code(detail_code: str | None) -> str | None:
    """세부 이유 코드를 팀 공통 실패 코드로 바꾼다. 모르는 코드는 NO_TRADES로 본다."""
    if detail_code is None:
        return None
    return REASON_CODE_MAP.get(detail_code, NO_TRADES)


def make_address_key(bjdong_cd: str | None, jibun: str | None) -> str | None:
    """'법정동코드(10자리)-본번(4자리)-부번(4자리)'. 값이 없거나 산 지번이면 None.

    산 지번은 지금 주소 키 형식에 표시할 칸이 없어서 만들지 않는다 (팀 확인 필요).
    """
    if not bjdong_cd or not jibun:
        return None
    code = bjdong_cd.strip()
    if not (len(code) == 10 and code.isdigit()):
        return None
    try:
        plat_gb, bun, ji = parse_jibun(jibun)
    except ValueError:
        return None
    if plat_gb != "0":
        return None
    return f"{code}-{bun}-{ji}"


def _ratio(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _flag(code, level, value, threshold, source) -> dict:
    return {"code": code, "level": level, "value": value, "threshold": threshold, "source": source}


# 건축물대장 용도에 이 말이 있고 "아파트"가 없으면 아파트가 아닌 주택으로 본다
NON_APARTMENT_HOUSING_WORDS = ("다세대", "연립", "다가구", "단독주택", "오피스텔")


def _register_says_not_apartment(est: PriceEstimate | None) -> bool:
    """건축물대장 용도(호실 용도가 있으면 그것, 없으면 기타용도)가 분명히 아파트가 아닌 주택이면 True. 모르면 False."""
    info = est.building_info if est is not None else None
    if info is None or not info.found:
        return False
    text = info.unit_purpose or info.etc_purpose
    if not text or "아파트" in text:
        return False
    return any(w in text for w in NON_APARTMENT_HOUSING_WORDS)


def price_flags(
    est: PriceEstimate | None,
    property_type: str,
    *,
    inflation_threshold: float = INFLATION_THRESHOLD,
) -> list[dict]:
    """시세·건물에서 나온 신호 목록.

    위반건축물 확인 안내는 아파트가 아닐 때만 넣는다. 안내 문장의 근거인 HUG 전세보증 조건이
    위반건축물 거절에서 아파트를 빼기 때문 (messages.py VIOLATION_BUILDING_CHECK_NEEDED).
    사용자가 아파트를 골랐어도 건축물대장 용도가 분명히 다세대·연립 같은 주택이면 넣는다.
    대장을 모르면 고른 유형을 따른다.
    """
    label = type_label(property_type)
    flags: list[dict] = []
    if est is not None:
        if est.reason_code == NO_BUILDING_TRADES:
            flags.append(_flag(
                NO_BUILDING_TRADES, LEVEL_CAUTION, 0, 1,
                f"국토교통부 {label} 매매 실거래가 (같은 건물 거래 건수, 준공 {NEW_BUILDING_YEARS}년 이내. "
                f"{NEW_BUILDING_YEARS}년은 팀 기준)",
            ))
        if INFLATION_WARNING in est.warnings and est.price_per_m2 and est.dong_reference_price_per_m2:
            flags.append(_flag(
                INFLATION_WARNING, LEVEL_CHECK,
                _ratio(est.price_per_m2 / est.dong_reference_price_per_m2 - 1), inflation_threshold,
                inflation_source(label, inflation_threshold),
            ))
        if FLAG_NON_RESIDENTIAL in est.building_flags:
            info = est.building_info
            what = (f"전유부 {info.unit_ho}호 용도: {info.unit_purpose}" if info is not None and info.unit_is_residential is False
                    else "일반건축물이고 주용도가 모두 주거용이 아님")
            flags.append(_flag(
                FLAG_NON_RESIDENTIAL, LEVEL_CAUTION, None, None,
                f"{HUG_EXCLUDED_NOTICE} 공공데이터 건축물대장 API ({what}), {HUG_EXCLUDED_BASIS}",
            ))
    checks = est.checks_needed if est is not None else [CHECK_VIOLATION]
    if CHECK_UNIT_PURPOSE in checks:
        flags.append(_flag(CHECK_UNIT_PURPOSE, LEVEL_CHECK, None, None, unit_purpose_source(est)))
    if CHECK_VIOLATION in checks and (normalize_type(property_type) != "apt" or _register_says_not_apartment(est)):
        flags.append(_flag(CHECK_VIOLATION, LEVEL_CHECK, None, None, VIOLATION_SOURCE))
    return flags


def build_price_result(
    est: PriceEstimate | None,
    *,
    property_type: str,
    area: float,
    deposit: int,
    senior_amount_used: int | None = None,
    base_date: date,
    period: tuple[str, str],
    bjdong_cd: str | None = None,
    jibun: str | None = None,
    failure: tuple[str, str] | None = None,
    inflation_threshold: float = INFLATION_THRESHOLD,
    data_source: str | None = None,
    cache_note: str | None = None,
    data_saved_at: str | None = None,
) -> dict:
    """추정 결과(est)를 팀 형식 조각으로 바꾼다 (네트워크 호출 없음).

    failure     : API 호출 자체가 실패했을 때 (팀 실패 코드, 이유). 이때 est는 None.
    data_source : 공공 API 응답을 어디서 받았는지 (api / cache / stale_cache). 모르면 None
    cache_note  : stale_cache일 때 안내 문구. 성공이면 reason에 넣는다
    data_saved_at : cache·stale_cache일 때 캐시 데이터 저장 시각(ISO 8601, +09:00). api면 None
    """
    price = est.price if est is not None and est.status == "estimated" else None

    if failure is not None:
        status_item = {"part": "price", "status": "failed", "reason_code": failure[0], "reason": failure[1]}
        if len(failure) > 2:  # 원문 오류(로그·디버그용). 화면에는 reason만 쓴다
            status_item["reason_detail"] = failure[2]
    elif price is None:
        status_item = {
            "part": "price", "status": "failed",
            "reason_code": map_reason_code(est.reason_code if est else None),
            "reason": est.reason if est else None,
        }
    else:
        status_item = {"part": "price", "status": "ok", "reason_code": None, "reason": cache_note}
    status_item["data_source"] = data_source
    status_item["data_saved_at"] = data_saved_at

    senior_ratio = None
    if senior_amount_used is not None:
        senior_ratio = calc_jeonse_ratio(senior_amount_used + deposit, price)

    price_card = {
        "deposit": int(deposit),
        "senior_amount_used": None if senior_amount_used is None else int(senior_amount_used),
        "estimated_price": price,
        "sample_count": est.sample_count if price is not None else 0,
        "method": est.basis if price is not None else None,
        "method_label": est.basis_label if price is not None else None,
        "base_date": base_date.isoformat(),
        "trade_period": {"from": period[0], "to": period[1]},
        "confidence": CONFIDENCE_KO.get(est.confidence) if price is not None and est.confidence else None,
        "jeonse_ratio": _ratio(calc_jeonse_ratio(deposit, price)),
        "senior_burden_ratio": _ratio(senior_ratio),
    }

    jb = (jibun or "").strip()
    if not jb and est is not None and est.building_info is not None:
        jb = est.building_info.jibun
    prop = {
        "address_key": make_address_key(bjdong_cd, jb),
        "housing_type": type_label(property_type),
        "exclusive_area_m2": area,
        "build_year": est.build_year if est is not None else None,
    }

    return {
        "data_status_item": status_item,
        "property": prop,
        "price_card": price_card,
        "flags": price_flags(est, property_type, inflation_threshold=inflation_threshold),
        "detail": est.to_dict() if est is not None else None,
    }


def analyze_price(
    property_type: str,
    lawd_cd: str,
    dong: str,
    building: str,
    area: float,
    deposit: int,
    *,
    senior_amount_used: int | None = None,
    months: int = 12,
    today: date | None = None,
    bjdong_cd: str | None = None,
    jibun: str | None = None,
    **kwargs,
) -> dict:
    """시세를 추정해서 팀 형식 조각(build_price_result 참고)으로 돌려준다.

    API 오류는 예외 대신 data_status_item의 실패 코드로 돌려준다.
        - 시군구코드(lawd_cd)가 5자리 숫자가 아님    -> ADDRESS_NOT_FOUND
        - API 응답이 XML이 아님                       -> PARSE_FAILED
        - 연결 실패, 서버 오류, 인증키 오류, 키 없음  -> API_UNAVAILABLE
    kwargs는 estimate_price 옵션 (trades, fetcher, building_fetcher, dong_nm, ho_nm, build_year 등).
    """
    if deposit <= 0:
        raise ValueError(f"보증금은 0보다 커야 합니다: {deposit}")
    ptype = normalize_type(property_type)
    today = today or date.today()
    period = _period(months, today)
    common = dict(
        property_type=ptype, area=area, deposit=deposit, senior_amount_used=senior_amount_used,
        base_date=today, period=period, bjdong_cd=bjdong_cd,
        jibun=jibun or (building.strip() if is_jibun(building) else None),
        inflation_threshold=kwargs.get("inflation_threshold", INFLATION_THRESHOLD),
    )

    if not (len(lawd_cd) == 5 and lawd_cd.isdigit()):
        return build_price_result(
            None, failure=(ADDRESS_NOT_FOUND, "주소에서 지역을 찾지 못해 시세를 계산하지 못했어요. 주소를 다시 확인해 주세요."), **common
        )
    error: RuntimeError | None = None
    with track_cache_usage() as events:  # 캐시를 썼는지 모아서 data_source에 쓴다
        try:
            est = estimate_price(
                ptype, lawd_cd, dong, building, area, months=months, today=today,
                bjdong_cd=bjdong_cd, jibun=jibun, **kwargs,
            )
        except RuntimeError as e:  # RTMSApiError, .env에 키가 없음
            est, error = None, e
    common["data_source"], common["cache_note"] = summarize_events(events)
    common["data_saved_at"] = cache_saved_at(events)

    if error is not None:
        # 원문 오류("API 오류 [04] HTTP_ERROR" 등)는 화면에 내보내지 않고 로그와 reason_detail에만 둔다
        log.warning("실거래가 조회 실패 (%s): %s", type(error).__name__, error)
        if isinstance(error, RTMSParseError):
            return build_price_result(None, failure=(PARSE_FAILED, PRICE_PARSE_FAILED_MSG, str(error)), **common)
        return build_price_result(None, failure=(API_UNAVAILABLE, PRICE_API_UNAVAILABLE_MSG, str(error)), **common)
    return build_price_result(est, **common)
