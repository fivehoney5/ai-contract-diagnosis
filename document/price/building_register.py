"""국토교통부 건축HUB 건축물대장정보 서비스(공공데이터포털) 클라이언트.

주소(시군구코드 5자리 + 법정동코드 5자리 + 지번)로 다음을 가져온다.
    - 건축년도 (사용승인일 useAprDay의 연도)
    - 주용도 (mainPurpsCdNm, etcPurps) -> 주거용인지 판단
    - 동·호를 넣으면 그 호의 전유부 용도 (근린생활시설로 등록된 호 찾기)
    - 동·호로 그 호의 전용면적 (find_unit_area, 면적을 입력하지 않았을 때 시세 산정에 씀)

쓰는 기능:
    - 표제부       : BldRgstHubService/getBrTitleInfo
    - 전유공용면적 : BldRgstHubService/getBrExposPubuseAreaInfo

위반건축물 여부:
    공공데이터포털 건축물대장 API(표제부, 총괄표제부, 기본개요, 전유부 등)에는 위반건축물 표시 항목이 없다
    (2026-11-25 확인). 위반건축물은 정부24·세움터에서 발급하는 건축물대장 열람본에만 표시되므로
    violation_building은 항상 None("알 수 없음")으로 두고, 나중에 대장 PDF/OCR 결과로 채운다.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, asdict

import requests

from ..api_cache import cached_call
from .rtms_client import USE_DEFAULT_CACHE, RTMSApiError, SUCCESS_CODES, _get_with_retry, load_service_key, resolve_cache

BASE_URL = "https://apis.data.go.kr/1613000/BldRgstHubService"
TITLE_OP = "getBrTitleInfo"
EXPOS_OP = "getBrExposPubuseAreaInfo"
CACHE_NAMESPACE = "building_register"
CACHE_TTL = 30 * 86400  # 대장은 자주 바뀌지 않아서 30일

# 주용도 코드 앞 2자리: 01 단독주택, 02 공동주택. 오피스텔은 업무시설(14)이지만 주거용으로 본다.
RESIDENTIAL_PURPOSE_PREFIXES = ("01", "02")

# 임차할 호실이 주거용이 아님(근린생활시설 등)이 확인됨: 전유부 호 용도가 비주거이거나, 일반건물 전체가 비주거 (팀 합의 2026-12-02)
FLAG_NON_RESIDENTIAL = "NON_RESIDENTIAL"
FLAG_VIOLATION_BUILDING = "VIOLATION_BUILDING"  # 위반건축물 (지금 API로는 알 수 없음, 나중에 채움)
CHECK_VIOLATION = "VIOLATION_BUILDING_CHECK_NEEDED"  # 위반건축물 여부를 사람이 확인해야 함
CHECK_VIOLATION_MESSAGE = "위반건축물 여부 확인 필요: 정부24·세움터에서 건축물대장을 열람해 '위반건축물' 표시가 있는지 확인하세요."
# 호실 용도 확인 필요: 건물에 근린생활시설 등 비주거 부분이 있는데 임차할 호실 용도를 확인하지 못함,
# 또는 같은 호가 여러 건이고 용도가 달라 어느 호인지 사람이 확인해야 함 (등급 영향 없음)
CHECK_UNIT_PURPOSE = "UNIT_PURPOSE_CHECK_NEEDED"
CHECK_UNIT_PURPOSE_MESSAGE = ("호실 용도 확인 필요: 건물에 근린생활시설 등 주거용이 아닌 부분이 있거나 같은 호수의 용도가 갈려 "
                              "계약할 호실의 용도를 확인하지 못했습니다. 건축물대장(집합건물이면 전유부)에서 계약할 호실의 용도를 확인하세요.")
UNIT_CHECK_AMBIGUOUS_HO = "ambiguous_ho"  # 같은 호수가 여러 동에 있고 용도가 갈림
UNIT_CHECK_UNKNOWN = "unit_unknown"  # 건물에 비주거 부분이 있는데 호실 용도를 모름 (호수 없음, 전유부에 없음, 일반건물 일부)
NON_RESIDENTIAL_WORD = "근린생활시설"
RESIDENTIAL_WORDS = ("주택", "다가구", "다세대", "연립", "아파트", "오피스텔")
CHECK_MESSAGES = {CHECK_VIOLATION: CHECK_VIOLATION_MESSAGE, CHECK_UNIT_PURPOSE: CHECK_UNIT_PURPOSE_MESSAGE}

_JIBUN_PARSE_RE = re.compile(r"^(산\s*)?(\d+)(?:-(\d+))?$")


class BuildingRegisterError(RTMSApiError):
    """건축물대장 API 오류."""


@dataclass
class BuildingInfo:
    sigungu_cd: str
    bjdong_cd: str
    jibun: str
    found: bool  # 건축물대장에 해당 지번 건물이 있는지
    building_name: str = ""
    address: str = ""  # 대장상 지번 주소 (platPlc)
    use_approval_date: str = ""  # 사용승인일 YYYYMMDD
    build_year: int | None = None
    main_purpose: str = ""  # 주용도 (예: 공동주택, 제2종근린생활시설)
    etc_purpose: str = ""  # 기타용도 (예: 다세대주택, 오피스텔)
    is_residential: bool | None = None  # 건물 주용도 기준 (주건축물이 모두 주거용이면 True)
    is_collective: bool | None = None  # 집합건축물이면 True, 일반건축물이면 False (regstrGbCd 2 / 1), 모르면 None
    unit_dong: str = ""
    unit_ho: str = ""
    unit_purpose: str = ""  # 해당 호 전유부 용도
    unit_is_residential: bool | None = None
    unit_check_reason: str = ""  # UNIT_PURPOSE_CHECK_NEEDED를 낸 이유 (UNIT_CHECK_AMBIGUOUS_HO / UNIT_CHECK_UNKNOWN)
    violation_building: bool | None = None  # None = 알 수 없음 (API에서 제공하지 않음)
    flags: list[str] = field(default_factory=list)
    checks_needed: list[str] = field(default_factory=lambda: [CHECK_VIOLATION])  # 사람이 확인해야 할 항목
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def parse_jibun(jibun: str) -> tuple[str, str, str]:
    """'355-14' -> ('0', '0355', '0014'), '산 12' -> ('1', '0012', '0000')."""
    m = _JIBUN_PARSE_RE.match(jibun.strip())
    if not m:
        raise ValueError(f"지번 형식이 아닙니다: {jibun!r} (예: '355-14', '316', '산 12-3')")
    plat_gb = "1" if m.group(1) else "0"
    return plat_gb, f"{int(m.group(2)):04d}", f"{int(m.group(3) or 0):04d}"


def split_bjdong_code(code: str, sigungu_cd: str | None = None) -> tuple[str, str]:
    """10자리 법정동코드('1150010300') 또는 (시군구 5자리, 법정동 5자리)를 나눈다."""
    code = code.strip()
    if len(code) == 10 and code.isdigit():
        return code[:5], code[5:]
    if len(code) == 5 and code.isdigit() and sigungu_cd:
        return sigungu_cd, code
    raise ValueError(f"법정동코드는 10자리(예: 1150010300)이거나 시군구코드와 함께 5자리여야 합니다: {code!r}")


def is_residential_purpose(purpose_cd: str, purpose_nm: str, etc_purpose: str) -> bool:
    if purpose_cd[:2] in RESIDENTIAL_PURPOSE_PREFIXES:
        return True
    text = f"{purpose_nm} {etc_purpose}"
    if "오피스텔" in text:
        return True
    return any(w in purpose_nm for w in ("주택", "공동주택", "다세대", "연립", "아파트"))


def _items(xml_text: str) -> list[ET.Element]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise BuildingRegisterError(f"건축물대장 응답을 해석할 수 없습니다: {xml_text[:200]!r}") from e
    if root.tag == "OpenAPI_ServiceResponse":
        msg = " / ".join(
            x for x in ((root.findtext(".//errMsg") or "").strip(), (root.findtext(".//returnAuthMsg") or "").strip()) if x
        )
        if "SERVICE_KEY_IS_NOT_REGISTERED" in msg:
            msg += " — 공공데이터포털에서 건축물대장정보 서비스 활용신청이 승인됐는지 확인하세요"
        raise BuildingRegisterError(f"건축물대장 API 오류: {msg or '알 수 없는 오류'}")
    code = (root.findtext("./header/resultCode") or "").strip()
    if code not in SUCCESS_CODES:
        raise BuildingRegisterError(f"건축물대장 API 오류 [{code}] {root.findtext('./header/resultMsg') or ''}")
    return list(root.iterfind("./body/items/item"))


def _t(item: ET.Element, tag: str) -> str:
    return (item.findtext(tag) or "").strip()


def _call_api(http, op: str, params: dict, timeout: float) -> str:
    """성공한 응답의 원본 XML 문자열. 오류면 BuildingRegisterError."""
    resp = _get_with_retry(http, f"{BASE_URL}/{op}", params, timeout, "건축물대장")
    if resp.status_code != 200:
        try:
            _items(resp.text)
        except BuildingRegisterError as e:
            raise BuildingRegisterError(f"HTTP {resp.status_code}: {e}") from None
        raise BuildingRegisterError(f"건축물대장 HTTP {resp.status_code}: {resp.text[:200]!r}")
    _items(resp.text)  # 오류 응답은 저장하지 않도록 여기서 확인
    return resp.text


def _call(http, op: str, params: dict, timeout: float, cache=None, service_key: str | None = None) -> list[ET.Element]:
    """같은 조회 조건이면 캐시의 원본 응답을 쓴다. API가 실패하면 만료된 저장본이라도 쓴다."""
    query = {k: v for k, v in params.items() if k != "serviceKey"}
    key = op + ":" + ":".join(f"{k}={query[k]}" for k in sorted(query))

    def fetch() -> str:
        return _call_api(http, op, dict(query, serviceKey=service_key or load_service_key()), timeout)

    text = cached_call(
        CACHE_NAMESPACE, key, fetch,
        ttl_seconds=CACHE_TTL, cache=cache, fallback_errors=(RuntimeError,),
    )
    return _items(text)


def fetch_building_info(
    bjdong_code: str,
    jibun: str,
    *,
    sigungu_cd: str | None = None,
    dong_nm: str | None = None,
    ho_nm: str | None = None,
    service_key: str | None = None,
    session: requests.Session | None = None,
    timeout: float = 10.0,
    cache=USE_DEFAULT_CACHE,
) -> BuildingInfo:
    """주소로 건축년도·주용도(와 호를 넣으면 그 호의 용도)를 가져온다.

    bjdong_code : 10자리 법정동코드 (예: '1150010300' = 서울 강서구 화곡동)
                  또는 5자리 법정동 부분 + sigungu_cd
    jibun       : '355-14' 같은 지번
    dong_nm     : 대장상 동 이름 (예: 'A동'). 여러 동이 있는 건물에서 정확히 고를 때
    ho_nm       : 호 (예: '401'). 넣으면 그 호의 전유부 용도도 확인
    cache       : 안 넘기면 실제 네트워크를 쓸 때(session 없음)만 기본 캐시를 쓴다. None이면 캐시 안 씀
    """
    sgg, bjd = split_bjdong_code(bjdong_code, sigungu_cd)
    plat_gb, bun, ji = parse_jibun(jibun)
    use = resolve_cache(cache, session)
    http = session or requests.Session()
    base = {
        "sigunguCd": sgg, "bjdongCd": bjd,
        "platGbCd": plat_gb, "bun": bun, "ji": ji, "numOfRows": 100, "pageNo": 1,
    }
    info = BuildingInfo(sigungu_cd=sgg, bjdong_cd=bjd, jibun=jibun.strip(), found=False)
    info.notes.append(CHECK_VIOLATION_MESSAGE)

    titles = _call(http, TITLE_OP, base, timeout, use, service_key)
    if not titles:
        info.notes.append("건축물대장 표제부에서 이 지번의 건물을 찾지 못했습니다 (법정동코드·지번 확인).")
        return info

    # 주건축물(부속건축물 제외)만, 동 이름을 넣었으면 그 동을 우선
    main = [t for t in titles if _t(t, "mainAtchGbCd") in ("0", "")] or titles
    if dong_nm:
        picked = [t for t in main if _norm_dong(_t(t, "dongNm")) == _norm_dong(dong_nm)]
        if picked:
            main = picked
        else:
            info.notes.append(f"대장에 '{dong_nm}' 동이 없어 지번의 대표 건물로 확인했습니다.")
    first = main[0]

    info.found = True
    info.building_name = _t(first, "bldNm")
    info.address = _t(first, "platPlc")
    days = sorted({_t(t, "useAprDay") for t in main if _t(t, "useAprDay").isdigit()})
    if days:
        info.use_approval_date = days[-1]  # 동마다 다르면 가장 늦은 날짜 (신축 여부를 보수적으로 판단)
        info.build_year = int(days[-1][:4])
        if len(days) > 1:
            info.notes.append(f"동마다 사용승인일이 달라({', '.join(days)}) 가장 늦은 날짜를 썼습니다.")
    else:
        info.notes.append("건축물대장에 사용승인일이 없습니다.")

    info.main_purpose = _t(first, "mainPurpsCdNm")
    info.etc_purpose = _t(first, "etcPurps")
    kinds = {_t(t, "regstrGbCd") for t in main} - {""}
    info.is_collective = True if kinds == {"2"} else False if kinds == {"1"} else None
    residential = [is_residential_purpose(_t(t, "mainPurpsCd"), _t(t, "mainPurpsCdNm"), _t(t, "etcPurps")) for t in main]
    info.is_residential = all(residential)
    # 건물 어딘가에 비주거 부분이 있음: 주용도가 비주거인 동이 있거나, 기타용도에 근린생활시설이 섞여 있음
    has_non_residential_part = not info.is_residential or any(NON_RESIDENTIAL_WORD in _t(t, "etcPurps") for t in main)
    # 일반건물 전체가 비주거: 호실 구분이 없으니 임차할 부분도 비주거로 본다 (기타용도에 주택이 섞이면 아님)
    whole_non_residential = (info.is_collective is False and not any(residential)
                             and not any(w in _t(t, "etcPurps") for t in main for w in RESIDENTIAL_WORDS))
    if not info.is_residential:
        names = sorted({_t(t, "mainPurpsCdNm") for t in main})
        info.notes.append(f"건물 주용도가 주거용이 아닙니다: {', '.join(names)}")

    if ho_nm:
        info.unit_dong, info.unit_ho = dong_nm or "", ho_nm
        units = _unit_rows(http, base, ho_nm, dong_nm, timeout, use, service_key)
        judged = [
            (u, is_residential_purpose(_t(u, "mainPurpsCd"), _t(u, "mainPurpsCdNm"), _t(u, "etcPurps")))
            for u in units
        ]
        if len({res for _, res in judged}) > 1:
            # 같은 호수가 여러 건(보통 동이 다름)이고 주거용 여부가 갈리면 첫 결과로 정하지 않는다
            dongs = sorted({_t(u, "dongNm") or "(동 없음)" for u in units})
            info.checks_needed.append(CHECK_UNIT_PURPOSE)
            info.unit_check_reason = UNIT_CHECK_AMBIGUOUS_HO
            info.notes.append(
                f"{ho_nm}호가 {len(units)}건({', '.join(dongs)})이고 용도가 달라 호 용도를 판정하지 않았습니다 "
                "(dong_nm에 계약서의 동을 넣어 주세요)."
            )
        elif units:
            u, res = judged[0]  # 후보가 여러 건이어도 주거용 여부가 모두 같으면 그대로 판정
            info.unit_purpose = _t(u, "mainPurpsCdNm") or _t(u, "etcPurps")
            info.unit_is_residential = res
            if not info.unit_is_residential:
                info.flags.append(FLAG_NON_RESIDENTIAL)
                info.notes.append(f"{ho_nm}호의 전유부 용도가 주거용이 아닙니다: {info.unit_purpose}")
        else:
            info.notes.append(f"전유부에서 {dong_nm + ' ' if dong_nm else ''}{ho_nm}호를 찾지 못했습니다.")

    # 호실 용도를 확인하지 못했을 때 (팀 합의 2026-12-02)
    #   - 일반건물 전체가 비주거면 NON_RESIDENTIAL (주의)
    #   - 건물에 비주거 부분이 있으면 UNIT_PURPOSE_CHECK_NEEDED (확인필요, 등급 영향 없음)
    if info.unit_is_residential is None and CHECK_UNIT_PURPOSE not in info.checks_needed and has_non_residential_part:
        if whole_non_residential:
            info.flags.append(FLAG_NON_RESIDENTIAL)
            info.notes.append("일반건축물이고 주건축물 용도가 모두 주거용이 아니어서 임차할 부분도 주거용이 아닌 것으로 봤습니다.")
        else:
            info.checks_needed.append(CHECK_UNIT_PURPOSE)
            info.unit_check_reason = UNIT_CHECK_UNKNOWN
            info.notes.append("건물에 근린생활시설 등 주거용이 아닌 부분이 있는데 계약할 호실의 용도를 확인하지 못했습니다.")
    return info


def _norm_dong(name: str | None) -> str:
    """'101동', '101 동', '101' -> '101'. 대장과 주소의 동 표기가 달라도 맞춰 본다."""
    text = (name or "").replace(" ", "")
    return text[:-1] if text.endswith("동") and len(text) > 1 else text


def _norm_ho(name: str | None) -> str:
    text = (name or "").replace(" ", "")
    return text[:-1] if text.endswith("호") and len(text) > 1 else text


def _parse_area(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value > 0 else None


AREA_PAGE_ROWS = 100
AREA_MAX_PAGES = 10  # 큰 단지에서 같은 호수가 수십 개 동에 있어도 1,000행까지 본다


def _expos_rows(http, params: dict, timeout: float, cache, service_key: str | None) -> list[ET.Element]:
    """전유공용면적을 쪽 단위로 끝까지 모은다 (같은 호수가 여러 동에 있으면 100행을 넘을 수 있음)."""
    rows: list[ET.Element] = []
    for page in range(1, AREA_MAX_PAGES + 1):
        items = _call(http, EXPOS_OP, dict(params, pageNo=page), timeout, cache, service_key)
        rows.extend(items)
        if len(items) < int(params["numOfRows"]):
            break
    return rows


def _unit_rows(http, base: dict, ho_nm: str, dong_nm: str | None, timeout: float, cache, service_key: str | None) -> list[ET.Element]:
    """전유공용면적에서 그 호(동을 넣으면 그 동의 호)의 '전유' 행만 돌려준다.

    대장의 호 이름은 '1003호'로 적힌 곳과 '1003'으로 적힌 곳이 있고, API는 정확히 같은 값만 찾는다.
    그래서 두 표기로 차례로 찾고, 동은 API 조건에 넣지 않고 '101동'과 '101'을 같게 보며 직접 거른다.
    """
    ho = _norm_ho(ho_nm)
    params = {k: v for k, v in base.items() if k not in ("hoNm", "dongNm", "pageNo")}
    params["numOfRows"] = AREA_PAGE_ROWS
    for ho_query in (f"{ho}호", ho):
        rows = _expos_rows(http, dict(params, hoNm=ho_query), timeout, cache, service_key)
        units = [u for u in rows if _t(u, "exposPubuseGbCdNm") == "전유" and _norm_ho(_t(u, "hoNm")) == ho]
        if dong_nm:
            units = [u for u in units if _norm_dong(_t(u, "dongNm")) == _norm_dong(dong_nm)]
        if units:
            return units
    return []


def find_unit_area(
    bjdong_code: str,
    jibun: str,
    *,
    ho_nm: str | None,
    dong_nm: str | None = None,
    sigungu_cd: str | None = None,
    service_key: str | None = None,
    session: requests.Session | None = None,
    timeout: float = 10.0,
    cache=USE_DEFAULT_CACHE,
) -> dict:
    """건축물대장 전유부에서 계약할 호실의 전용면적(㎡)을 찾는다.

    돌려주는 값: {"area_m2": float | None, "note": str}
    확실한 값 하나를 고를 수 없으면 area_m2는 None이고 note에 이유를 적는다 (면적을 지어내지 않음).
        - 호수를 모름, 지번 형식이 아님, API 오류
        - 전유부에 그 호가 없음 (다가구 같은 일반건축물은 전유부가 없음)
        - 같은 호수가 여러 동에 있는데 동을 모르고 면적도 서로 다름
        - 한 호에 전유 행이 여러 개 (복층 등)
    같은 호수가 여러 동에 있어도 전유면적이 모두 같으면 그 값을 쓴다 (어느 동이든 면적은 같음).
    """
    ho = _norm_ho(ho_nm)
    if not ho:
        return {"area_m2": None, "note": "호수를 몰라 건축물대장에서 전용면적을 찾지 않았어요."}
    try:
        sgg, bjd = split_bjdong_code(bjdong_code, sigungu_cd)
        plat_gb, bun, ji = parse_jibun(jibun)
    except ValueError as e:
        return {"area_m2": None, "note": "주소 형식 때문에 건축물대장에서 전용면적을 찾지 못했어요.", "detail": str(e)}

    base = {"sigunguCd": sgg, "bjdongCd": bjd, "platGbCd": plat_gb, "bun": bun, "ji": ji}
    try:
        units = _unit_rows(session or requests.Session(), base, ho, dong_nm, timeout, resolve_cache(cache, session), service_key)
    except RuntimeError as e:  # BuildingRegisterError, .env에 키가 없음
        return {"area_m2": None, "note": "건축물대장을 조회하지 못해 전용면적을 자동으로 찾지 못했어요.", "detail": str(e)}

    label = f"{dong_nm + ' ' if dong_nm else ''}{ho}호"
    if not units:
        return {"area_m2": None, "note": f"건축물대장 전유부에서 {label}를 찾지 못해 전용면적을 자동으로 채우지 않았어요."}

    by_dong: dict[str, list[ET.Element]] = {}
    for u in units:
        by_dong.setdefault(_norm_dong(_t(u, "dongNm")), []).append(u)
    if any(len(rows_) > 1 for rows_ in by_dong.values()):
        return {"area_m2": None, "note": f"건축물대장에 {label}의 전유 부분이 여러 개(복층 등)라 전용면적을 자동으로 채우지 않았어요."}

    areas = {_parse_area(_t(u, "area")) for u in units}
    if None in areas:
        return {"area_m2": None, "note": f"건축물대장에 {label}의 전유면적이 비어 있어 자동으로 채우지 않았어요."}
    if len(areas) > 1:
        names = sorted(_t(u, "dongNm") or "(동 없음)" for u in units)
        dongs = ", ".join(names[:5]) + (f" 외 {len(names) - 5}개" if len(names) > 5 else "")
        return {"area_m2": None, "note": f"{ho}호가 여러 동({dongs})에 있고 면적이 달라 전용면적을 자동으로 채우지 않았어요. 동을 함께 입력해 주세요."}
    area = areas.pop()
    note = f"전용면적은 건축물대장 값({area:g}㎡)을 썼어요."
    if len(units) > 1:
        note += f" ({ho}호가 {len(units)}개 동에 있지만 면적이 모두 같아요.)"
    return {"area_m2": area, "note": note}
