"""사용자가 입력한 주소(도로명 또는 지번)를 팀 주소 키로 바꾼다.

주소 키: "법정동코드(10자리)-본번(4자리)-부번(4자리)", 예: "1168010100-0123-0000"
실패해도 예외를 던지지 않고 팀 실패 코드(ADDRESS_NOT_FOUND, API_UNAVAILABLE, PARSE_FAILED)를 돌려준다.
"""

from __future__ import annotations

import logging
import re

from ..api_cache import DATA_SOURCE_STALE, cached_call, default_cache, summarize_events, track_cache_usage
from .cache import AddressCache, normalize_cache_key
from .juso_client import (
    JusoApiError,
    JusoKeywordError,
    JusoParseError,
    clean_keyword,
    search_juso,
)

ADDRESS_NOT_FOUND = "ADDRESS_NOT_FOUND"
API_UNAVAILABLE = "API_UNAVAILABLE"
PARSE_FAILED = "PARSE_FAILED"

log = logging.getLogger(__name__)

SOURCE = "행정안전부 도로명주소 검색 API (juso.go.kr)"
# 주소 API 조회 실패 시 화면에 보여 줄 문장 (원문 오류는 reason_detail과 로그에만. 시세 모듈과 같은 방식)
ADDRESS_API_UNAVAILABLE_MSG = "주소 확인 서비스에 일시적으로 연결하지 못했어요. 잠시 후 다시 시도해 주세요."
ADDRESS_PARSE_FAILED_MSG = "주소 확인 서비스에서 정보를 받지 못했어요. 잠시 후 다시 시도해 주세요."
MAX_CANDIDATES = 5

CACHE_NAMESPACE = "juso"
CACHE_TTL = 30 * 86400  # 주소는 잘 바뀌지 않지만 신축·도로명 변경이 있어서 한 달 뒤엔 다시 조회
USE_DEFAULT_CACHE = object()  # cache를 따로 안 넘겼다는 표시

# 끝에 붙은 "101동 1203호", "B동 302호", "제1203호", "401호". 동은 숫자·영문이나 한 글자(가동)만 인정한다
# ("화곡동 401호"의 화곡동은 법정동 이름이라 건물 동으로 보지 않음).
_UNIT_RE = re.compile(
    r"(?:^|[\s,])(?:제?\s*(?P<dong>[A-Za-z0-9]+|[가-힣])\s*동\s*)?제?\s*(?P<ho>[A-Za-z]?\d+[A-Za-z]?)\s*호\s*$"
)
_FLOOR_RE = re.compile(r"(?:^|[\s,])(?:지하\s*)?\d+\s*층(?=\s|$)")
_PAREN_RE = re.compile(r"\([^)]*\)")
# 검색 결과가 0건이면 "...로 12-3" 또는 "...동 산 12-3"까지만 잘라서 한 번 더 찾는다 (뒤에 붙은 건물명 등 제거)
_CORE_RE = re.compile(r"^(.*?(?:로|길)\s*\d+(?:-\d+)?|.*?(?:동|리|가)\s*(?:산\s*)?\d+(?:-\d+)?)(?=\s|$)")
# 검색어 속 도로명+건물번호("노해로 508", "동일로218길 12-3")와 법정동+지번("상계동 720", "개화동 산 12-3").
# 이름은 공백으로 나뉜 한 덩어리 전체를 잡아 "새노해로"가 "노해로"로 읽히지 않게 한다.
_ROAD_NUM_RE = re.compile(r"(?:^|\s)(\S+?(?:로|길))\s*(\d+)(?:-(\d+))?(?=\s|$)")
_JIBUN_NUM_RE = re.compile(r"(?:^|\s)(\S+?(?:동|리|가))\s*(산\s*)?(\d+)(?:-(\d+))?(?=\s|$)")


def split_unit(text: str) -> tuple[str, str | None, str | None]:
    """주소 끝의 동·호를 떼어 (나머지 주소, 동, 호)로 돌려준다. '동'·'호' 글자는 뺀다 (예: '101', 'B', '1203')."""
    m = _UNIT_RE.search(text)
    if not m:
        return text, None, None
    return text[: m.start()].rstrip(" ,"), m.group("dong"), m.group("ho")


def build_keyword(text: str) -> str:
    """API 검색어로 쓸 수 있게 괄호 내용, 층, 특수문자를 지운다."""
    text = _PAREN_RE.sub(" ", text)
    text = _FLOOR_RE.sub(" ", text)
    text = text.replace(",", " ")
    return clean_keyword(text)


def make_address_key(bjdong_cd: str, bun: str, ji: str) -> str:
    return f"{bjdong_cd}-{bun}-{ji}"


def _num4(value) -> str:
    return f"{int(str(value).strip() or 0):04d}"


def juso_to_address(j: dict) -> dict:
    """API juso 항목 하나를 팀 주소 정보로 바꾼다. 필수 값이 이상하면 ValueError."""
    bjdong_cd = str(j.get("admCd", "")).strip()
    if not (len(bjdong_cd) == 10 and bjdong_cd.isdigit()):
        raise ValueError(f"법정동코드(admCd)가 10자리 숫자가 아닙니다: {bjdong_cd!r}")
    mt = str(j.get("mtYn", "0")).strip()
    if mt not in ("0", "1"):
        raise ValueError(f"산 여부(mtYn)가 0/1이 아닙니다: {mt!r}")
    bun = _num4(j.get("lnbrMnnm", ""))
    ji = _num4(j.get("lnbrSlno", ""))
    if bun == "0000":
        raise ValueError("본번(lnbrMnnm)이 비어 있습니다")

    is_mountain = mt == "1"
    jibun = str(int(bun)) + (f"-{int(ji)}" if int(ji) else "")
    if is_mountain:
        jibun = f"산 {jibun}"
    return {
        # 산 지번은 지금 주소 키 형식에 표시할 칸이 없어서 null (팀 확인 필요). 나머지 칸은 채운다.
        "address_key": None if is_mountain else make_address_key(bjdong_cd, bun, ji),
        "bjdong_cd": bjdong_cd,
        "sigungu_cd": bjdong_cd[:5],
        "plat_gb": mt,  # 건축물대장 platGbCd: "0" 대지, "1" 산
        "is_mountain": is_mountain,
        "bun": bun,
        "ji": ji,
        "jibun": jibun,  # 시세 모듈 jibun 인자 형식 ("355-14", "산 12-3")
        "legal_dong_name": str(j.get("emdNm", "")).strip(),  # 법정 읍면동 이름 (실거래가 umdNm과 비교)
        "ri_name": str(j.get("liNm", "")).strip() or None,
        "road_address": str(j.get("roadAddr", "")).strip(),
        "jibun_address": str(j.get("jibunAddr", "")).strip(),
        "zip_code": str(j.get("zipNo", "")).strip() or None,
        "building_name": str(j.get("bdNm", "")).strip() or None,
        "building_mgmt_no": str(j.get("bdMgtSn", "")).strip() or None,
        "is_apartment_complex": str(j.get("bdKdcd", "")).strip() == "1",  # 공동주택 여부
    }


# 같은 지번에 건물이 여러 개일 때 건물마다 값이 다를 수 있는 칸
BUILDING_FIELDS = ("road_address", "zip_code", "building_name", "building_mgmt_no", "is_apartment_complex")


def _compact(text: str | None) -> str:
    return "".join((text or "").split())


def _pick_building(group: list[dict], input_text: str, unit_dong: str | None, notes: list[str]) -> dict:
    """같은 지번의 건물 중 하나를 고른다.

    건물이 하나면 그대로 쓴다. 여러 개면 건물명(bdNm)이 입력 주소에 들어 있거나
    입력한 동("B동")으로 끝나는 건물이 딱 하나일 때만 그 건물을 고르고,
    못 고르면 건물 단위 칸(BUILDING_FIELDS)을 null로 두고 building_candidates에 후보를 남긴다.
    """
    if len(group) == 1:
        return dict(group[0], building_candidates=[])

    # 법정동 이름("역삼동")이 건물명 일부("역삼")와 겹쳐 잘못 고르지 않게 뺀다
    text = _compact(input_text).replace(_compact(group[0]["legal_dong_name"]), " ")
    dong = _compact(unit_dong)
    matched = []
    for a in group:
        name = _compact(a["building_name"])
        if name and (name in text or (dong and name.endswith(dong))):
            matched.append(a)

    candidates = [{k: a[k] for k in ("building_name", "road_address", "building_mgmt_no")} for a in group]
    names = ", ".join(sorted({a["building_name"] or a["road_address"] for a in group}))
    if len(matched) == 1:
        notes.append(f"같은 지번에 건물이 {len(group)}개 있어 입력과 맞는 '{matched[0]['building_name']}'을 고름 ({names})")
        return dict(matched[0], building_candidates=candidates)

    address = dict(group[0], building_candidates=candidates)
    for k in BUILDING_FIELDS:
        address[k] = None
    # 지번주소 끝에 붙은 건물명도 뗀다
    first_name = group[0]["building_name"]
    if first_name and address["jibun_address"].endswith(" " + first_name):
        address["jibun_address"] = address["jibun_address"][: -len(first_name) - 1]
    notes.append(f"같은 지번에 건물이 {len(group)}개 있어 건물을 정하지 못함, 건물 정보는 비워 둠 ({names})")
    return address


def _int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _exact_match(j: dict, keyword: str) -> bool:
    """API juso 항목의 도로명+건물번호(본번·부번)나 법정동+지번이 검색어와 정확히 같은지 본다.

    "노해로 508"로 찾으면 API가 "노해로 508-2"도 같이 주므로, 번호까지 같은 후보만 남기려고 쓴다.
    이름과 번호를 한 쌍으로 비교한다 (이름이 부분만 같으면 일치로 보지 않음).
    """
    road = (_compact(j.get("rn")), _int(j.get("buldMnnm")), _int(j.get("buldSlno")) or 0)
    if road[0]:
        for m in _ROAD_NUM_RE.finditer(keyword):
            if (m.group(1), int(m.group(2)), int(m.group(3) or 0)) == road:
                return True
    area = _compact(j.get("liNm")) or _compact(j.get("emdNm"))
    lot = (area, "1" if str(j.get("mtYn", "0")).strip() == "1" else "0",
           _int(j.get("lnbrMnnm")), _int(j.get("lnbrSlno")) or 0)
    if area:
        for m in _JIBUN_NUM_RE.finditer(keyword):
            if (m.group(1), "1" if m.group(2) else "0", int(m.group(3)), int(m.group(4) or 0)) == lot:
                return True
    return False


def _lot_id(addr: dict) -> tuple:
    return addr["bjdong_cd"], addr["plat_gb"], addr["bun"], addr["ji"]


def _candidate(addr: dict) -> dict:
    keys = ("address_key", "road_address", "jibun_address", "building_name", "is_mountain")
    return {k: addr[k] for k in keys}


def _result(status, reason_code=None, reason=None, address=None, candidates=None, notes=None, input_text="",
            reason_detail=None):
    return {
        "status": status,  # "ok" 또는 "failed"
        "reason_code": reason_code,
        "reason": reason,  # 화면에 보여 줄 문장
        "reason_detail": reason_detail,  # 원문 오류(로그·디버그용). 화면에 쓰지 않음
        "input": input_text,
        "address": address,
        "candidates": candidates or [],
        "notes": notes or [],
        "source": SOURCE,
    }


def _search(keyword, api_key, session, cache):
    if cache is USE_DEFAULT_CACHE:
        # 실제 네트워크를 쓸 때(session 없음)만 공통 캐시를 쓴다. API가 실패하면 만료된 저장본이라도 쓴다
        common = default_cache() if session is None else None
        result = cached_call(
            CACHE_NAMESPACE, normalize_cache_key(keyword),
            lambda: search_juso(keyword, api_key=api_key, session=session),
            ttl_seconds=CACHE_TTL, cache=common,
            fallback_errors=(JusoApiError, JusoParseError),  # 검색어 오류(JusoKeywordError)는 저장본으로 덮지 않음
            dump=lambda v: [v[0], v[1]], load=lambda v: (int(v[0]), list(v[1])),
        )
        return result
    if cache is not None:
        hit = cache.get(keyword)
        if hit is not None:
            return hit
    total, juso = search_juso(keyword, api_key=api_key, session=session)
    if cache is not None:
        cache.save(keyword, total, juso)
    return total, juso


def resolve_address(
    text: str,
    *,
    dong_nm: str | None = None,
    ho_nm: str | None = None,
    api_key: str | None = None,
    session=None,
    cache: AddressCache | None = USE_DEFAULT_CACHE,  # type: ignore[assignment]
) -> dict:
    """주소 문자열을 주소 키와 법정동코드·지번·동·호로 바꾼다. 예외를 던지지 않는다.

    dong_nm, ho_nm을 넣으면 주소 끝에서 읽은 동·호보다 우선한다.
    cache를 안 넘기면 공통 공공 API 캐시(document/api_cache)를 쓰고(session을 넣으면 안 씀),
    None이면 캐시를 쓰지 않는다. API가 실패했는데 저장본이 있으면 그것으로 찾고 notes에 남긴다.
    결과 모양은 README.md 참고.
    """
    original = text or ""
    rest, parsed_dong, parsed_ho = split_unit(original.strip())
    keyword = build_keyword(rest)
    notes: list[str] = []

    if len(keyword) < 2:
        return _result("failed", ADDRESS_NOT_FOUND, "주소를 입력해 주세요 (예: 서울 강남구 테헤란로 152).", input_text=original)

    try:
        with track_cache_usage() as events:
            searched = keyword
            total, juso = _search(keyword, api_key, session, cache)
            if total == 0:
                m = _CORE_RE.match(keyword)
                core = m.group(1).strip() if m else ""
                if core and core != keyword:
                    searched = core
                    total, juso = _search(core, api_key, session, cache)
                    if total:
                        notes.append(f"'{keyword}'로 찾지 못해 '{core}'로 다시 찾음")
        source, cache_note = summarize_events(events)
        if source == DATA_SOURCE_STALE:
            notes.append(cache_note.replace("공공 데이터", "도로명주소").replace("자료로 계산했어요", "주소 정보를 썼어요"))
    except JusoKeywordError as e:
        return _result("failed", ADDRESS_NOT_FOUND, f"주소를 다시 확인해 주세요: {e.message}", input_text=original,
                       reason_detail=f"도로명주소 API 검색어 오류 {e.code}: {e.message}")
    except JusoParseError as e:
        log.warning("주소 조회 실패 (PARSE_FAILED): %s", e)
        return _result("failed", PARSE_FAILED, ADDRESS_PARSE_FAILED_MSG, input_text=original, reason_detail=str(e))
    except JusoApiError as e:
        log.warning("주소 조회 실패 (API_UNAVAILABLE): %s", e)
        return _result("failed", API_UNAVAILABLE, ADDRESS_API_UNAVAILABLE_MSG, input_text=original, reason_detail=str(e))

    if total == 0 or not juso:
        return _result("failed", ADDRESS_NOT_FOUND, "일치하는 주소를 찾지 못했어요. 도로명과 건물번호, 또는 동과 지번으로 입력해 주세요.", input_text=original)

    try:
        addrs = [juso_to_address(j) for j in juso]
    except (ValueError, TypeError) as e:
        log.warning("주소 조회 실패 (PARSE_FAILED): 응답 값 이상 %s", e)
        return _result("failed", PARSE_FAILED, ADDRESS_PARSE_FAILED_MSG, input_text=original,
                       reason_detail=f"도로명주소 API 응답 값이 이상합니다: {e}")

    lots: dict[tuple, list[dict]] = {}
    for a in addrs:
        lots.setdefault(_lot_id(a), []).append(a)

    if len(lots) > 1 and total <= len(juso):
        # 후보가 여러 지번이어도 입력한 건물번호·지번과 정확히 같은 지번이 하나뿐이면 그 지번을 쓴다
        exact: dict[tuple, list[dict]] = {}
        for j, a in zip(juso, addrs):
            if _exact_match(j, searched):
                exact.setdefault(_lot_id(a), []).append(a)
        if len(exact) == 1:
            notes.append(f"주소 후보 {total}건 중 입력한 번호와 정확히 같은 후보를 고름 ({next(iter(exact.values()))[0]['jibun_address']})")
            lots = exact

    if len(lots) > 1 or total > len(juso):
        firsts = [group[0] for group in lots.values()][:MAX_CANDIDATES]
        return _result(
            "failed",
            ADDRESS_NOT_FOUND,
            f"주소 후보가 {total}곳이라 하나로 정하지 못했어요. 건물번호나 지번까지 입력해 주세요.",
            candidates=[_candidate(a) for a in firsts],
            input_text=original,
        )

    group = next(iter(lots.values()))
    # 시세 모듈(건축물대장) 형식에 맞춤: 동은 "101동"/"A동", 호는 "1203"
    unit_dong = dong_nm or (f"{parsed_dong}동" if parsed_dong else None)
    address = _pick_building(group, original, unit_dong, notes)
    if address["is_mountain"]:
        notes.append("산 지번이라 주소 키를 만들지 않음 (팀 형식 확인 필요)")
    address["dong_nm"] = unit_dong
    address["ho_nm"] = ho_nm or parsed_ho
    return _result("ok", address=address, notes=notes, input_text=original)


def to_price_args(address: dict) -> dict:
    """resolve_address 결과의 address를 시세 모듈 analyze_price 키워드 인자로 바꾼다.

    analyze_price(property_type, area=..., deposit=..., **to_price_args(addr))
    building에는 지번을 넣는다 (시세 모듈은 지번으로 같은 건물을 먼저 찾음).
    """
    return {
        "lawd_cd": address["sigungu_cd"],
        "dong": address["legal_dong_name"],
        "building": address["jibun"],
        "bjdong_cd": address["bjdong_cd"],
        "jibun": address["jibun"],
        "dong_nm": address.get("dong_nm"),
        "ho_nm": address.get("ho_nm"),
    }
