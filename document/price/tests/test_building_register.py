"""건축물대장 모듈 오프라인 테스트 (API 호출 없음).

실행: python -m unittest discover -s tests -v
"""

import os
import re
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))  # 저장소 루트

from document.price.building_register import (  # noqa: E402
    CHECK_UNIT_PURPOSE,
    FLAG_NON_RESIDENTIAL,
    UNIT_CHECK_AMBIGUOUS_HO,
    UNIT_CHECK_UNKNOWN,
    BuildingInfo,
    BuildingRegisterError,
    fetch_building_info,
    find_unit_area,
    is_residential_purpose,
    parse_jibun,
    split_bjdong_code,
)
from document.price.estimator import BUILD_YEAR_UNKNOWN, NO_BUILDING_TRADES, estimate_price  # noqa: E402
from document.price.rtms_client import Trade  # noqa: E402


def title(dong="", use_apr="20150518", purps_cd="02000", purps="공동주택", etc="다세대주택", main_atch="0", regstr=""):
    return (
        f"<item><platPlc>서울특별시 강서구 화곡동 355-14번지</platPlc><bldNm>위하우스</bldNm><regstrGbCd>{regstr}</regstrGbCd>"
        f"<dongNm>{dong}</dongNm><mainAtchGbCd>{main_atch}</mainAtchGbCd><useAprDay>{use_apr}</useAprDay>"
        f"<mainPurpsCd>{purps_cd}</mainPurpsCd><mainPurpsCdNm>{purps}</mainPurpsCdNm><etcPurps>{etc}</etcPurps></item>"
    )


def unit(ho, purps_cd, purps, gb="전유", dong=""):
    return (
        f"<item><dongNm>{dong}</dongNm><hoNm>{ho}</hoNm><exposPubuseGbCdNm>{gb}</exposPubuseGbCdNm>"
        f"<mainPurpsCd>{purps_cd}</mainPurpsCd><mainPurpsCdNm>{purps}</mainPurpsCdNm><etcPurps>{purps}</etcPurps></item>"
    )


def resp(items, code="00"):
    return (
        f"<response><header><resultCode>{code}</resultCode><resultMsg>OK</resultMsg></header>"
        f"<body><items>{''.join(items)}</items><totalCount>{len(items)}</totalCount></body></response>"
    )


class FakeResp:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status


class FakeSession:
    def __init__(self, by_op):
        self.by_op, self.calls = by_op, []

    def get(self, url, params=None, timeout=None):
        op = url.rsplit("/", 1)[1]
        self.calls.append((op, params))
        return FakeResp(self.by_op[op])


class ParseTests(unittest.TestCase):
    def test_parse_jibun(self):
        self.assertEqual(parse_jibun("355-14"), ("0", "0355", "0014"))
        self.assertEqual(parse_jibun("316"), ("0", "0316", "0000"))
        self.assertEqual(parse_jibun("산 12-3"), ("1", "0012", "0003"))
        with self.assertRaises(ValueError):
            parse_jibun("강서로 139")

    def test_split_code(self):
        self.assertEqual(split_bjdong_code("1150010300"), ("11500", "10300"))
        self.assertEqual(split_bjdong_code("10300", "11500"), ("11500", "10300"))
        with self.assertRaises(ValueError):
            split_bjdong_code("10300")

    def test_residential(self):
        self.assertTrue(is_residential_purpose("02000", "공동주택", "다세대주택"))
        self.assertTrue(is_residential_purpose("01000", "단독주택", "다가구주택"))
        self.assertTrue(is_residential_purpose("14000", "업무시설", "오피스텔"))
        self.assertFalse(is_residential_purpose("04000", "제2종근린생활시설", "사무소"))
        self.assertFalse(is_residential_purpose("03000", "소매점", "소매점"))


class FetchTests(unittest.TestCase):
    def test_build_year_and_params(self):
        s = FakeSession({"getBrTitleInfo": resp([title("A동"), title("B동")])})
        info = fetch_building_info("1150010300", "355-14", service_key="k", session=s)
        self.assertTrue(info.found)
        self.assertEqual(info.build_year, 2015)
        self.assertTrue(info.is_residential)
        self.assertEqual(info.flags, [])
        self.assertIsNone(info.violation_building)
        p = s.calls[0][1]
        self.assertEqual((p["sigunguCd"], p["bjdongCd"], p["bun"], p["ji"], p["platGbCd"]), ("11500", "10300", "0355", "0014", "0"))

    def test_latest_approval_date_when_dongs_differ(self):
        s = FakeSession({"getBrTitleInfo": resp([title("A동", "20150518"), title("B동", "20240301")])})
        info = fetch_building_info("1150010300", "355-14", service_key="k", session=s)
        self.assertEqual(info.build_year, 2024)

    def test_dong_nm_picks_that_dong(self):
        s = FakeSession({"getBrTitleInfo": resp([title("A동", "20150518"), title("B동", "20240301")])})
        info = fetch_building_info("1150010300", "355-14", dong_nm="A동", service_key="k", session=s)
        self.assertEqual(info.build_year, 2015)

    def test_general_building_all_non_residential_is_flag(self):
        # 일반건물 전체가 근린생활시설이면 호실 구분이 없으니 임차할 부분도 근생으로 본다 (팀 합의 2026-12-02)
        s = FakeSession({"getBrTitleInfo": resp([title(purps_cd="04000", purps="제2종근린생활시설", etc="사무소", regstr="1")])})
        info = fetch_building_info("1150010300", "355-14", service_key="k", session=s)
        self.assertIs(info.is_collective, False)
        self.assertEqual(info.flags, [FLAG_NON_RESIDENTIAL])
        self.assertNotIn(CHECK_UNIT_PURPOSE, info.checks_needed)

    def test_collective_non_residential_without_ho_needs_unit_check(self):
        # 집합건물은 호실마다 용도가 다를 수 있어 호수 없이는 판정하지 않고 전유부 확인 안내
        s = FakeSession({"getBrTitleInfo": resp([title(purps_cd="04000", purps="제2종근린생활시설", etc="사무소", regstr="2")])})
        info = fetch_building_info("1150010300", "355-14", service_key="k", session=s)
        self.assertIs(info.is_collective, True)
        self.assertEqual(info.flags, [])
        self.assertIn(CHECK_UNIT_PURPOSE, info.checks_needed)
        self.assertEqual(info.unit_check_reason, UNIT_CHECK_UNKNOWN)

    def test_general_building_mixed_with_house_needs_unit_check(self):
        # 상가주택: 주용도는 근생이지만 기타용도에 주택이 있으면 임차할 부분 용도를 모름
        s = FakeSession({"getBrTitleInfo": resp([title(purps_cd="04000", purps="제2종근린생활시설",
                                                       etc="제2종근린생활시설, 다가구주택", regstr="1")])})
        info = fetch_building_info("1150010300", "355-14", service_key="k", session=s)
        self.assertEqual(info.flags, [])
        self.assertIn(CHECK_UNIT_PURPOSE, info.checks_needed)

    def test_residential_building_with_neighborhood_part_needs_unit_check(self):
        s = FakeSession({"getBrTitleInfo": resp([title(etc="다세대주택, 근린생활시설", regstr="2")])})
        info = fetch_building_info("1150010300", "355-14", service_key="k", session=s)
        self.assertTrue(info.is_residential)
        self.assertEqual(info.flags, [])
        self.assertIn(CHECK_UNIT_PURPOSE, info.checks_needed)

    def test_residential_unit_in_mixed_building_has_no_signal(self):
        s = FakeSession({
            "getBrTitleInfo": resp([title(etc="다세대주택, 근린생활시설", regstr="2")]),
            "getBrExposPubuseAreaInfo": resp([unit("301", "02000", "다세대주택")]),
        })
        info = fetch_building_info("1150010300", "355-14", ho_nm="301", service_key="k", session=s)
        self.assertTrue(info.unit_is_residential)
        self.assertEqual(info.flags, [])
        self.assertNotIn(CHECK_UNIT_PURPOSE, info.checks_needed)

    def test_residential_unit_in_non_residential_building_has_no_signal(self):
        s = FakeSession({
            "getBrTitleInfo": resp([title(purps_cd="04000", purps="제2종근린생활시설", etc="근린생활시설", regstr="2")]),
            "getBrExposPubuseAreaInfo": resp([unit("501", "02000", "다세대주택")]),
        })
        info = fetch_building_info("1150010300", "355-14", ho_nm="501", service_key="k", session=s)
        self.assertEqual(info.flags, [])
        self.assertNotIn(CHECK_UNIT_PURPOSE, info.checks_needed)

    def test_plain_residential_building_has_no_unit_check(self):
        s = FakeSession({"getBrTitleInfo": resp([title(regstr="2")])})
        info = fetch_building_info("1150010300", "355-14", service_key="k", session=s)
        self.assertEqual(info.flags, [])
        self.assertNotIn(CHECK_UNIT_PURPOSE, info.checks_needed)

    def test_unit_purpose_flag(self):
        s = FakeSession({
            "getBrTitleInfo": resp([title(etc="다세대주택, 근린생활시설")]),
            "getBrExposPubuseAreaInfo": resp([unit("101", "03000", "소매점"), unit("101", "02000", "계단실", gb="공용")]),
        })
        info = fetch_building_info("1150010300", "355-14", ho_nm="101", service_key="k", session=s)
        self.assertTrue(info.is_residential)
        self.assertFalse(info.unit_is_residential)
        self.assertEqual(info.unit_purpose, "소매점")
        self.assertEqual(info.flags, [FLAG_NON_RESIDENTIAL])
        self.assertEqual(s.calls[1][1]["hoNm"], "101호")  # 대장 표기 '101호'부터 찾음

    def test_same_ho_in_two_dongs_with_different_purpose_needs_check(self):
        s = FakeSession({
            "getBrTitleInfo": resp([title("A동"), title("B동")]),
            "getBrExposPubuseAreaInfo": resp([unit("101", "02000", "다세대주택", dong="A동"),
                                              unit("101", "03000", "소매점", dong="B동")]),
        })
        info = fetch_building_info("1150010300", "355-14", ho_nm="101", service_key="k", session=s)
        self.assertIsNone(info.unit_is_residential)
        self.assertEqual(info.flags, [])  # 첫 결과로 판정하지 않음
        self.assertIn(CHECK_UNIT_PURPOSE, info.checks_needed)
        self.assertEqual(info.unit_check_reason, UNIT_CHECK_AMBIGUOUS_HO)
        self.assertTrue(any("A동, B동" in n for n in info.notes))

    def test_same_ho_in_two_dongs_with_same_purpose_is_judged(self):
        s = FakeSession({
            "getBrTitleInfo": resp([title("A동"), title("B동")]),
            "getBrExposPubuseAreaInfo": resp([unit("101", "02000", "다세대주택", dong="A동"),
                                              unit("101", "02000", "다세대주택", dong="B동")]),
        })
        info = fetch_building_info("1150010300", "355-14", ho_nm="101", service_key="k", session=s)
        self.assertTrue(info.unit_is_residential)
        self.assertNotIn(CHECK_UNIT_PURPOSE, info.checks_needed)

    def test_dong_nm_picks_that_unit(self):
        s = FakeSession({
            "getBrTitleInfo": resp([title("A동"), title("B동")]),
            "getBrExposPubuseAreaInfo": resp([unit("101", "02000", "다세대주택", dong="A동"),
                                              unit("101", "03000", "소매점", dong="B동")]),
        })
        info = fetch_building_info("1150010300", "355-14", dong_nm="B동", ho_nm="101", service_key="k", session=s)
        self.assertFalse(info.unit_is_residential)
        self.assertEqual(info.flags, [FLAG_NON_RESIDENTIAL])
        self.assertNotIn(CHECK_UNIT_PURPOSE, info.checks_needed)

    def test_not_found(self):
        s = FakeSession({"getBrTitleInfo": resp([])})
        info = fetch_building_info("1150010300", "9999-99", service_key="k", session=s)
        self.assertFalse(info.found)
        self.assertIsNone(info.build_year)

    def test_error_code(self):
        s = FakeSession({"getBrTitleInfo": resp([], code="03")})
        with self.assertRaises(BuildingRegisterError):
            fetch_building_info("1150010300", "355-14", service_key="k", session=s)


def T(name, area, price, jibun, year, dong="화곡동"):
    return Trade("rowhouse", name, dong, jibun, area, price * 10_000, date(2026, 10, 1), "3", build_year=year)  # 가격은 만원으로 적음


NEIGHBORS = [T(f"이웃{i}", 45.0, 20000 + i * 100, str(i + 10), 2012) for i in range(3)]
NEW_NEIGHBORS = [T(f"신축이웃{i}", 45.0, 30000 + i * 100, str(i + 20), 2024) for i in range(3)]


def fake_register(year, flags=()):
    calls = []

    def f(bjdong_cd, jibun, **kw):
        calls.append((bjdong_cd, jibun, kw))
        return BuildingInfo("11500", "10300", jibun, True, build_year=year, flags=list(flags))

    f.calls = calls
    return f


class EstimateWithRegisterTests(unittest.TestCase):
    def est(self, building, register, **kw):
        return estimate_price("rowhouse", "11500", "화곡동", building, 45.0, trades=NEIGHBORS + NEW_NEIGHBORS,
                              today=date(2026, 11, 25), building_fetcher=register, **kw)

    def test_without_register_unknown(self):
        e = self.est("123-4", fake_register(2012))
        self.assertEqual(e.reason_code, BUILD_YEAR_UNKNOWN)

    def test_register_fills_old_building_year(self):
        reg = fake_register(2012)
        e = self.est("123-4", reg, bjdong_cd="1150010300")
        self.assertEqual(e.status, "estimated")
        self.assertEqual(e.build_year, 2012)
        self.assertEqual(e.build_year_source, "building_register")
        self.assertEqual(e.price, 20100 * 10_000)
        self.assertEqual(reg.calls[0][:2], ("1150010300", "123-4"))

    def test_register_new_building_is_no_price(self):
        e = self.est("123-4", fake_register(2025), bjdong_cd="1150010300")
        self.assertEqual(e.reason_code, NO_BUILDING_TRADES)

    def test_input_build_year_wins(self):
        e = self.est("123-4", fake_register(2025), bjdong_cd="1150010300", build_year=2012)
        self.assertEqual(e.build_year_source, "input")
        self.assertEqual(e.status, "estimated")

    def test_flags_passed_through(self):
        e = self.est("123-4", fake_register(2012, [FLAG_NON_RESIDENTIAL]), bjdong_cd="1150010300")
        self.assertEqual(e.building_flags, [FLAG_NON_RESIDENTIAL])
        self.assertEqual(e.to_dict()["building_flags"], [FLAG_NON_RESIDENTIAL])

    def test_violation_check_always_requested(self):
        for e in (self.est("123-4", fake_register(2012)),
                  self.est("123-4", fake_register(2012), bjdong_cd="1150010300")):
            self.assertEqual(e.checks_needed, ["VIOLATION_BUILDING_CHECK_NEEDED"])
            self.assertTrue(e.to_dict()["check_messages"][0].startswith("위반건축물 여부 확인 필요"))

    def test_jibun_from_trades_when_name_given(self):
        reg = fake_register(2012)
        self.est("이웃0", reg, bjdong_cd="1150010300")
        self.assertEqual(reg.calls[0][1], "10")

    def test_register_failure_does_not_break_estimate(self):
        def broken(*a, **kw):
            raise BuildingRegisterError("점검 중")

        e = self.est("123-4", broken, bjdong_cd="1150010300")
        self.assertEqual(e.reason_code, BUILD_YEAR_UNKNOWN)
        self.assertTrue(any("건축물대장 조회 실패" in n for n in e.notes))


def area_unit(ho, area, dong="", gb="전유"):
    return (
        f"<item><dongNm>{dong}</dongNm><hoNm>{ho}</hoNm><exposPubuseGbCdNm>{gb}</exposPubuseGbCdNm>"
        f"<mainPurpsCd>02000</mainPurpsCd><mainPurpsCdNm>공동주택</mainPurpsCdNm><area>{area}</area></item>"
    )


class AreaSession(FakeSession):
    """실제 API처럼 hoNm이 정확히 같은 행만 돌려주고, numOfRows·pageNo로 나눠 준다."""

    def __init__(self, rows, titles=()):
        super().__init__({})
        self.rows = rows  # (호 이름, item XML)
        self.titles = list(titles)

    def get(self, url, params=None, timeout=None):
        self.calls.append((url.rsplit("/", 1)[1], params))
        if url.endswith("getBrTitleInfo"):
            return FakeResp(resp(self.titles))
        hit = [x for ho, x in self.rows if ho == params["hoNm"]]
        n, page = int(params["numOfRows"]), int(params["pageNo"])
        return FakeResp(resp(hit[(page - 1) * n: page * n]))


def area_rows(*items):
    return [(re.search(r"<hoNm>(.*?)</hoNm>", x).group(1), x) for x in items]


class UnitAreaTests(unittest.TestCase):
    def find(self, rows, **kw):
        s = AreaSession(area_rows(*rows))
        kw.setdefault("ho_nm", "301")
        return find_unit_area("1150010300", "355-14", service_key="k", session=s, **kw), s

    def test_unit_purpose_finds_ho_written_with_suffix(self):
        # 대장에 '1003호', 동은 '626동'으로 적힌 단지: 주소 모듈은 '1003', '626'처럼 글자를 떼고 넘김
        s = AreaSession(area_rows(unit("1003호", "03000", "소매점", dong="626동")), titles=[title("626동", regstr="2")])
        info = fetch_building_info("1150010300", "355-14", dong_nm="626", ho_nm="1003", service_key="k", session=s)
        self.assertFalse(info.unit_is_residential)
        self.assertFalse(any("동이 없어" in n for n in info.notes))  # '626'과 대장의 '626동'을 같은 동으로 봄
        self.assertEqual(info.flags, [FLAG_NON_RESIDENTIAL])

    def test_single_unit_area(self):
        r, s = self.find([area_unit("301", "29.8"), area_unit("301", "5.1", gb="공용")])
        self.assertEqual(r["area_m2"], 29.8)
        self.assertIn("건축물대장 값(29.8㎡)", r["note"])
        self.assertEqual([c[1]["hoNm"] for c in s.calls], ["301호", "301"])  # '301호'로 없으면 '301'로 다시 찾음

    def test_ho_name_with_ho_suffix(self):
        r, s = self.find([area_unit("1003호", "58.01", dong="626동")], dong_nm="626", ho_nm="1003")
        self.assertEqual(r["area_m2"], 58.01)
        self.assertEqual(len(s.calls), 1)

    def test_pages_are_collected(self):
        rows = [area_unit("1003호", "5.13", dong=f"{600 + i}동", gb="공용") for i in range(150)]
        rows.append(area_unit("1003호", "58.01", dong="799동"))
        r, s = self.find(rows, dong_nm="799동", ho_nm="1003")
        self.assertEqual(r["area_m2"], 58.01)
        self.assertEqual([c[1]["pageNo"] for c in s.calls], [1, 2])

    def test_dong_and_ho_spelling_is_normalized(self):
        rows = [area_unit("1001", "59.94", dong="101"), area_unit("1001", "84.97", dong="102")]
        r, _ = self.find(rows, dong_nm="101동", ho_nm="1001호")
        self.assertEqual(r["area_m2"], 59.94)

    def test_no_ho_asks_for_input(self):
        r, s = self.find([], ho_nm=None)
        self.assertIsNone(r["area_m2"])
        self.assertEqual(s.calls, [])  # 호수가 없으면 API를 부르지 않음

    def test_unit_not_in_register(self):
        r, _ = self.find([])  # 다가구 같은 일반건축물은 전유부가 없음
        self.assertIsNone(r["area_m2"])
        self.assertIn("찾지 못해", r["note"])

    def test_same_ho_in_dongs_with_different_area_is_not_guessed(self):
        r, _ = self.find([area_unit("301", "59.94", dong="101동"), area_unit("301", "84.97", dong="102동")])
        self.assertIsNone(r["area_m2"])
        self.assertIn("101동, 102동", r["note"])

    def test_same_ho_in_dongs_with_same_area_is_used(self):
        r, _ = self.find([area_unit("301", "59.94", dong="101동"), area_unit("301", "59.94", dong="102동")])
        self.assertEqual(r["area_m2"], 59.94)
        self.assertIn("면적이 모두 같습니다", r["note"])

    def test_several_exclusive_rows_in_one_unit_is_not_summed(self):
        r, _ = self.find([area_unit("301", "40.0"), area_unit("301", "12.5")])  # 복층 등
        self.assertIsNone(r["area_m2"])

    def test_blank_area_is_not_used(self):
        r, _ = self.find([area_unit("301", "")])
        self.assertIsNone(r["area_m2"])

    def test_api_error_asks_for_input(self):
        r, _ = self.find_error()
        self.assertIsNone(r["area_m2"])
        self.assertIn("조회하지 못해", r["note"])

    def find_error(self):
        s = FakeSession({"getBrExposPubuseAreaInfo": resp([], code="30")})  # 인증키 오류 같은 실패 응답
        return find_unit_area("1150010300", "355-14", ho_nm="301", service_key="k", session=s), s

    def test_bad_jibun(self):
        r = find_unit_area("1150010300", "강서로 139", ho_nm="301", service_key="k", session=FakeSession({}))
        self.assertIsNone(r["area_m2"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
