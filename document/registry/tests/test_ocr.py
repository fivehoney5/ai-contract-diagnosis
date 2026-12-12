"""등기부 스캔본·사진 OCR 경로 테스트.

- 가짜 OCR 엔진 테스트: 글자 상자를 직접 만들어 칸 나누기, 행 묶기, 취소선, 신뢰도 처리를 본다 (Pillow·numpy만 필요).
- 실제 OCR 테스트: 가상 등기부 PDF를 사진처럼 만들어(기울기·흐림·노이즈) RapidOCR로 읽고 글자 층 결과와 비교한다.
  rapidocr·onnxruntime·pdfplumber·reportlab·한글 글꼴이 있어야 한다 (없으면 건너뜀). 쪽마다 몇 초 걸린다.
실행 (저장소 루트에서): python -m unittest discover -s document/registry/tests -v
"""

import os
import sys
import unittest
from datetime import date
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

try:
    import numpy  # noqa: F401
    from PIL import Image, ImageDraw
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False

try:
    import onnxruntime  # noqa: F401
    import pdfplumber  # noqa: F401
    import rapidocr  # noqa: F401
    import reportlab  # noqa: F401
    HAVE_OCR = True
except ImportError:
    HAVE_OCR = False

from fake_registry import find_korean_font, make_pdf, sample_pages  # noqa: E402

from document.registry import analyze_registry, ocr_reader  # noqa: E402
from document.registry.ocr_reader import Box, _snap, _split_box, fix_text, match_title  # noqa: E402

FONT = find_korean_font()
TODAY = date(2026, 11, 26)


def box(text, x0, y0, x1=None, score=0.99, h=24):
    x1 = x1 if x1 is not None else x0 + 22 * len(text)
    return (text, [(x0, y0), (x1, y0), (x1, y0 + h), (x0, y0 + h)], score)


GAP_HEAD = [box("순위번호", 100, 200), box("등기목적", 220, 200), box("접수", 420, 200),
            box("등기원인", 600, 200), box("권리자 및 기타사항", 800, 200)]


def page(items_by_line):
    return [it for line in items_by_line for it in line]


class FakeEngine:
    """그림을 받으면 미리 정한 상자를 돌려준다 (쪽 순서대로)."""

    def __init__(self, pages):
        self.pages = list(pages)
        self.i = 0

    def __call__(self, image):
        p = self.pages[self.i]
        self.i += 1
        return p


def blank(n=1, size=(1400, 1400)):
    return [Image.new("RGB", size, "white") for _ in range(n)]


def basic_page(score=0.99, amount_score=0.99):
    return page([
        [box("[집합건물] 서울특별시 가상구 가상동 1 가상아파트 제101동 제3층 제302호", 100, 40)],
        [box("[갑 구 1(소유권에 관한 사항)", 100, 150)],
        GAP_HEAD,
        [box("1", 110, 260), box("소유권보존", 220, 258), box("2015년4월20일", 420, 258), box("소유자 가상건설주식회사", 800, 258)],
        [box("2", 110, 330), box("소유권이전", 220, 330), box("2020년1월2일", 420, 330), box("매매", 600, 330),
         box("소유자홍길동 800101-1234567", 800, 330, score=score)],
        [box("1을 구1(소유권 이외의 권리에 관한 사항)", 100, 430)],
        [box("순위번호", 100, 480), box("등기목적", 220, 480), box("접수", 420, 480),
                      box("등기원인", 600, 480), box("권리자 및 기타사항", 800, 480)],
        # 날짜·금액 줄이 순위번호보다 몇 픽셀 위에 잡혀도 같은 행이어야 한다
        [box("2021년3월4일", 420, 532), box("채권최고액 금120,000,000원", 800, 532, score=amount_score)],
        [box("1", 110, 545, h=18), box("근저당권설정", 220, 540)],
        [box("근저당권자 주식회사가상은행", 800, 566)],
        [box("열람일시 : 2026년11월25일 10시00분00초", 100, 1300)],
    ])


@unittest.skipUnless(HAVE_PIL, "Pillow·numpy 없음")
class FakeOcrTest(unittest.TestCase):
    def run_pages(self, pages, images=None):
        return analyze_registry(images or blank(len(pages)), engine=FakeEngine(pages), today=TODAY)

    def test_rows_and_columns(self):
        r = self.run_pages([basic_page()])
        self.assertEqual(r["data_status_item"]["status"], "ok", r["data_status_item"])
        ents = {(e["section"], e["rank"]): e for e in r["detail"]["entries"]}
        self.assertEqual(ents[("gap", "2")]["kind"], "ownership_transfer")
        self.assertEqual(ents[("gap", "2")]["holder"], "***")  # 띄어쓰기를 잃은 개인 이름도 가린다
        m = ents[("eul", "1")]
        self.assertEqual((m["kind"], m["amount"], m["receipt_date"]), ("mortgage", 120000000, "2021-03-04"))
        self.assertEqual(r["senior_amount_used"], 120000000)
        card = r["registry_card"]
        self.assertEqual(card["read_method"], "ocr")
        self.assertGreater(card["ocr_score"], 0.9)
        self.assertEqual(card["issued_date"], "2026-11-25")

    def test_low_score_amount_is_unreadable(self):
        r = self.run_pages([basic_page(amount_score=0.7)])
        self.assertIsNone(r["senior_amount_used"])
        self.assertFalse(r["registry_card"]["senior_amount_complete"])
        self.assertIn("SENIOR_AMOUNT_UNREADABLE", [f["code"] for f in r["flags"]])

    def test_low_page_score_fails(self):
        low = [(t, b, 0.5) for t, b, _ in basic_page()]
        r = self.run_pages([low])
        self.assertEqual(r["data_status_item"]["reason_code"], "PARSE_FAILED")
        self.assertIn("사진 글자가 흐려", r["data_status_item"]["reason"])

    def test_missed_section_title_fails(self):
        p = [it for it in basic_page() if "을 구" not in it[0]]
        r = self.run_pages([p])
        self.assertEqual(r["data_status_item"]["reason_code"], "PARSE_FAILED")
        self.assertIn("갑구와 을구", r["data_status_item"]["reason"])

    def test_missing_rank_fails(self):
        # 갑구 1번 행을 통째로 놓치면 순위번호가 2부터 시작한다 -> 빠진 행이 있으니 판단보류
        p = [it for it in basic_page() if it[0] not in ("소유권보존", "소유자 가상건설주식회사")
             and not (it[0] == "1" and it[1][0][1] == 260) and it[0] != "2015년4월20일"]
        r = self.run_pages([p])
        self.assertEqual(r["data_status_item"]["reason_code"], "PARSE_FAILED")
        self.assertIn("순위번호", r["data_status_item"]["reason"])

    def test_no_table(self):
        r = self.run_pages([[box("아무 글자", 100, 100)]])
        self.assertIn("사진에서 등기부 표", r["data_status_item"]["reason"])

    def test_first_section_title_missed_fails(self):
        # 실제 폰 사진: 맨 위 "【갑 구】"의 【가 잘려 ".갑 구 1("로 읽힘 -> 제목으로 인정
        p = [("．갑 구 1(소유권에 관한 사항)" if "갑 구" in t else t, b, s) for t, b, s in basic_page()]
        self.assertEqual(self.run_pages([p])["data_status_item"]["status"], "ok")
        # 제목을 아예 못 읽으면 갑구 표를 통째로 놓치므로 판단보류
        p = [it for it in basic_page() if "갑 구" not in it[0]]
        r = self.run_pages([p])
        self.assertEqual(r["data_status_item"]["reason_code"], "PARSE_FAILED")
        self.assertIn("표 위의 제목", r["data_status_item"]["reason"])

    # ---- 일부만 읽은 등기부는 "읽음"이 아니라 판단보류 (2026-12-01 흐린 사진에서 을구 1행만 읽고 선순위 0원으로 나온 문제) ----

    def assert_failed(self, r, words):
        self.assertEqual(r["data_status_item"]["reason_code"], "PARSE_FAILED", r["data_status_item"])
        self.assertIsNone(r["senior_amount_used"])
        self.assertIn(words, r["data_status_item"]["reason"])

    def test_header_missed_rows_dropped_fails(self):
        # 갑구 머리글을 못 읽으면 갑구 행이 통째로 버려진다 (흐린 사진: "순위번호"를 "위변호"로 읽음)
        p = [it for it in basic_page() if it not in GAP_HEAD]
        self.assert_failed(self.run_pages([p]), "머리글")

    def test_ranks_unread_fails(self):
        # 을구 순위번호를 못 읽으면 을구 행이 한 덩어리로 뭉쳐 순위번호 없는 행 하나가 된다
        p = [it for it in basic_page() if not (it[0] == "1" and it[1][0][1] == 545)]
        self.assert_failed(self.run_pages([p]), "을구 순위번호")

    def test_section_title_without_rows_fails(self):
        # 을구 제목·머리글만 읽고 항목을 하나도 못 읽음
        p = [it for it in basic_page() if not 530 <= it[1][0][1] <= 570]
        self.assert_failed(self.run_pages([p]), "을구 제목은 읽었지만")

    def test_purpose_unread_fails(self):
        # 가로 640픽셀로 줄인 사진: 을구 머리글 "등기목적"과 그 칸 글자를 못 읽었는데 표 테두리로 행이 나뉘어
        # 살아 있는 근저당이 "기타"가 되고 선순위 0원으로 나왔다 (2026-12-12)
        p = [it for it in basic_page() if it[0] != "근저당권설정" and not (it[0] == "등기목적" and it[1][0][1] == 480)]
        self.assertEqual(len(p), len(basic_page()) - 2)
        self.assert_failed(self.run_pages([p]), "을구 일부 줄의 등기목적")
        # 한 글자를 잘못 읽어 어느 권리인지 모르는 경우, 아는 말이 섞였지만 금액이 적힌 경우
        for bad in ("근저당권선정", "근저당건변경"):
            with self.subTest(bad):
                p = [(bad if t == "근저당권설정" else t, b, s) for t, b, s in basic_page()]
                self.assert_failed(self.run_pages([p]), "을구 일부 줄의 등기목적")
        # 말소 줄에 근저당 줄이 섞여 금액이 같이 있으면 그 근저당을 놓친 것이다
        p = basic_page() + [box("2", 110, 640), box("1번근저당권설정등기말소", 220, 640, x1=400),
                            box("채권최고액 금240,000,000원", 800, 660)]
        self.assert_failed(self.run_pages([p]), "을구 일부 줄의 등기목적")
        # 갑구에서 못 읽은 줄은 가압류·신탁일 수 있다
        self.assert_failed(self.run_pages([basic_page() + [box("3", 110, 380), box("가입류", 220, 380)]]),
                           "갑구 일부 줄의 등기목적")

    def test_known_other_purpose_is_read(self):
        # 판정에 쓰지 않는 등기(표시변경 등)와 말소된 줄은 판단보류로 만들지 않는다
        rows = [box("2-1", 110, 380), box("2번등기명의인표시변경", 220, 380, x1=410)]
        r = self.run_pages([basic_page() + rows])
        self.assertEqual(r["data_status_item"]["status"], "ok", r["data_status_item"])
        self.assertEqual(r["senior_amount_used"], 120000000)
        p = [("근저당권선정" if t == "근저당권설정" else t, b, s) for t, b, s in basic_page()]
        p += [box("2", 110, 640), box("1번근저당권설정등기말소", 220, 640, x1=400)]
        r = self.run_pages([p])
        self.assertEqual(r["data_status_item"]["status"], "ok", r["data_status_item"])
        self.assertEqual(r["senior_amount_used"], 0)

    def test_explicit_empty_eul_is_read_but_low_confidence_and_wrong_section_fail(self):
        empty_eul = [it for it in basic_page() if not 530 <= it[1][0][1] <= 570]
        result = self.run_pages([empty_eul + [box("기록사항 없음", 160, 540)]])
        self.assertEqual(result["data_status_item"]["status"], "ok", result["data_status_item"])
        self.assertEqual(result["senior_amount_used"], 0)
        self.assert_failed(
            self.run_pages([empty_eul + [box("기록사항 없음", 160, 540, score=0.70)]]),
            "을구 제목은 읽었지만",
        )
        self.assert_failed(
            self.run_pages([empty_eul + [box("기록사항 없음", 160, 110)]]),
            "을구 제목은 읽었지만",
        )

    def test_gap_missing_fails(self):
        # 갑구(소유권)를 못 읽으면 가압류·압류를 확인할 수 없다
        p = [it for it in basic_page() if not 150 <= it[1][0][1] <= 330]
        self.assert_failed(self.run_pages([p]), "소유자 기록(갑구)")

    def test_eul_missing_fails(self):
        # 을구 쪽을 안 찍었거나 잘린 사진: 갑구만 읽고 을구 제목이 없다 -> 근저당을 놓쳐 선순위 0원이 되므로 판단보류
        p = [it for it in basic_page() if it[1][0][1] < 430 or it[1][0][1] >= 1300]
        self.assert_failed(self.run_pages([p]), "을구(근저당 등 빚 기록) 쪽을 찾지 못했어요")
        # 실제 등기부처럼 을구 제목 아래 "기록사항 없음"이 있으면 빈 을구로 읽는다
        r = self.run_pages([p + [box("1을 구1(소유권 이외의 권리에 관한 사항)", 100, 430), box("기록사항 없음", 160, 480)]])
        self.assertEqual(r["data_status_item"]["status"], "ok", r["data_status_item"])
        self.assertEqual(r["senior_amount_used"], 0)

    def test_unread_page_fails(self):
        # 두 장 중 한 장을 하나도 못 읽으면 그 장의 권리를 놓친다
        self.assert_failed(self.run_pages([basic_page(), [box("흐릿", 100, 100, score=0.3)]]), "2번째")

    def test_blank_last_page_with_end_mark(self):
        # 마지막 쪽에 "이하여백"과 꼬리말만 있으면 놓친 권리가 없다 (실제 열람용 등기부에서 확인)
        last = page([[box("-- 이 하 여 백 --", 300, 100)], [box("열람일시 : 2026년11월25일 10시00분00초", 100, 1300)]])
        r = self.run_pages([basic_page(), last])
        self.assertEqual(r["data_status_item"]["status"], "ok", r["data_status_item"])
        self.assertEqual(r["senior_amount_used"], 120000000)

    def test_section_title_covered_by_watermark(self):
        # 구 이름이 "을 O 구"로 깨져도 뒤 문구로 을구를 알아본다. 갑구·을구가 섞이지 않아야 한다
        broken = {"[갑 구 1(소유권에 관한 사항)": "갑 (소유권에 관한 사항)",
                  "1을 구1(소유권 이외의 권리에 관한 사항)": "을 O 구 (소유권 이외의 권리에 관한 사항 )"}
        p = [(broken.get(text, text), pts, score) for text, pts, score in basic_page()]
        self.assertEqual(sum(text in broken.values() for text, _, _ in p), 2)
        r = self.run_pages([p])
        self.assertEqual(r["data_status_item"]["status"], "ok", r["data_status_item"])
        ents = {(e["section"], e["rank"]): e["kind"] for e in r["detail"]["entries"]}
        self.assertEqual(ents, {("gap", "1"): "ownership_preservation", ("gap", "2"): "ownership_transfer",
                                ("eul", "1"): "mortgage"})

    # ---- 건물 유형: 사진에 표제부·쪽 머리가 없으면 등기부만으로는 모른다 ----

    def no_header_page(self):
        return [it for it in basic_page() if "[집합건물]" not in it[0]]

    def test_collective_from_header(self):
        card = self.run_pages([basic_page()])["registry_card"]
        self.assertEqual((card["is_collective_building"], card["building_type_basis"]), (True, "registry"))
        self.assertNotIn("TITLE_SECTION_CHECK_NEEDED", [f["code"] for f in self.run_pages([basic_page()])["flags"]])

    def test_unknown_building_uses_property_type(self):
        r = analyze_registry(blank(1), engine=FakeEngine([self.no_header_page()]), today=TODAY, property_type="아파트")
        card = r["registry_card"]
        self.assertEqual((card["is_collective_building"], card["building_type_basis"]), (True, "property_type"))
        codes = [f["code"] for f in r["flags"]]
        self.assertNotIn("HIDDEN_SENIOR_CLAIM_CHECK_NEEDED", codes)  # 아파트인데 "다가구 등" 안내가 나오면 안 됨
        self.assertNotIn("LAND_RIGHT_CHECK_NEEDED", codes)  # 표제부를 안 읽었으니 대지권 없음으로 보지 않음
        # 입력 유형만 믿었으므로 표제부 쪽도 올리라는 확인필요 안내 (다가구인데 연립·다세대를 고른 경우 대비)
        flag = [f for f in r["flags"] if f["code"] == "TITLE_SECTION_CHECK_NEEDED"]
        self.assertEqual(len(flag), 1)
        self.assertEqual(flag[0]["level"], "확인필요")
        self.assertIn("표제부가 나온 쪽", flag[0]["source"])
        self.assertIn("대지권", flag[0]["source"])  # 아파트는 다가구 대신 대지권 등 표제부 내용 안내
        self.assertNotIn("다가구", flag[0]["source"])
        villa = analyze_registry(blank(1), engine=FakeEngine([self.no_header_page()]), today=TODAY, property_type="연립다세대")
        src = [f for f in villa["flags"] if f["code"] == "TITLE_SECTION_CHECK_NEEDED"][0]["source"]
        self.assertIn("다가구", src)  # 빌라는 다가구와 헷갈리기 쉬워 다른 세대 보증금 안내

    def test_unknown_building_without_property_type(self):
        r = self.run_pages([self.no_header_page()])
        self.assertEqual(r["registry_card"]["building_type_basis"], "unknown")
        flag = [f for f in r["flags"] if f["code"] == "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED"][0]
        self.assertIn("표제부를 읽지 못해", flag["source"])
        self.assertNotIn("다가구 등은", flag["source"])

    @staticmethod
    def struck_image():
        img = blank(1)[0]
        d = ImageDraw.Draw(img)
        # 을구 1번 근저당권설정 행 글자 가운데를 지나는 빨간 줄
        for x0, x1, y in ((220, 220 + 22 * 6, 552), (800, 800 + 22 * 14, 578), (420, 420 + 22 * 10, 544),
                          (800, 800 + 22 * 16, 544)):
            d.line([(x0, y), (x1, y)], fill=(220, 0, 0), width=2)
        return img

    def test_strike_only_stays_active(self):
        # OCR 취소선만으로는 말소로 보지 않는다 (선을 잘못 잡으면 살아 있는 근저당이 사라짐). 확인필요 신호
        r = analyze_registry([self.struck_image()], engine=FakeEngine([basic_page()]), today=TODAY)
        m = {(e["section"], e["rank"]): e for e in r["detail"]["entries"]}[("eul", "1")]
        self.assertEqual((m["status"], m["cancel_basis"]), ("active", ["strike_unconfirmed"]))
        self.assertEqual(r["senior_amount_used"], 120000000)
        flag = [f for f in r["flags"] if f["code"] == "STRIKE_WITHOUT_CANCEL_ENTRY"]
        self.assertEqual((flag[0]["level"], flag[0]["value"]), ("확인필요", 1))

    def test_strike_with_cancel_entry(self):
        p = basic_page() + [box("2", 110, 640), box("1번근저당권설정등기말소", 220, 640, x1=400), box("2023년9월12일", 420, 640)]
        r = analyze_registry([self.struck_image()], engine=FakeEngine([p]), today=TODAY)
        m = {(e["section"], e["rank"]): e for e in r["detail"]["entries"]}[("eul", "1")]
        self.assertEqual((m["status"], m["cancel_basis"]), ("cancelled", ["strike", "note"]))
        self.assertEqual(r["senior_amount_used"], 0)
        self.assertNotIn("STRIKE_WITHOUT_CANCEL_ENTRY", [f["code"] for f in r["flags"]])

    def test_text_is_not_strike(self):
        r = self.run_pages([basic_page()])
        self.assertTrue(all(e["status"] == "active" for e in r["detail"]["entries"]))


class HelperTest(unittest.TestCase):
    def test_titles(self):
        self.assertEqual(match_title("1을구1(소유권 이외의 권리에 관한 사항)")[0], "eul")
        self.assertEqual(match_title("[갑 구 ](소유권에 관한 사항)")[0], "gap")
        self.assertEqual(match_title("[표제 부1(전유부분의 건물의 표시)"), ("title", "unit"))
        self.assertEqual(match_title("소유권이전")[0], None)
        # 열람용 PDF는 큰 "열 람 용" 글자가 구 이름 위에 겹쳐 구 이름이 깨지거나 빠진다. 뒤 고정 문구로 맞춘다
        self.assertEqual(match_title("을 O 구 (소유권 이외의 권리에 관한 사항 )")[0], "eul")
        self.assertEqual(match_title("구 (소유권 이외의 권리에 관한 사항 )")[0], "eul")
        self.assertEqual(match_title("갑 (소유권에 관한 사항)")[0], "gap")
        self.assertEqual(match_title("(소유권에 관한 사항)")[0], "gap")
        # 표 안 글자에 같은 낱말이 섞인 줄은 제목이 아니다
        self.assertEqual(match_title("1 소유권이전 2020년1월2일 (소유권에 관한 사항)")[0], None)

    @unittest.skipUnless(HAVE_PIL, "Pillow·numpy 없음")
    def test_header_cols_follow_vertical_rules(self):
        # 실제 등기부는 머리글이 칸 가운데에 있다. 세로 테두리가 보이면 그 위치가 칸 경계다
        from PIL import ImageDraw

        from document.registry.ocr_reader import _header_cols, _ink_mask, _line_cells, _ocr_header_map, _to_boxes

        img = Image.new("RGB", (1400, 400), "white")
        d = ImageDraw.Draw(img)
        for x in (60, 200, 520, 760, 1000, 1390):
            d.line([(x, 50), (x, 390)], fill="black", width=2)
        head = _to_boxes([box("순위번호", 80, 100), box("등기목적", 300, 100), box("접", 600, 100),
                          box("수", 660, 100), box("등기원인", 820, 100), box("권리자 및 기타사항", 1080, 100)])
        hm = _ocr_header_map(head)
        self.assertIn("receipt", hm.values())  # 띄어 쓴 "접 수"
        cols = _header_cols(head, hm, _ink_mask(img, 200))
        self.assertEqual([k for _, k in cols], ["rank", "purpose", "receipt", "cause", "holder"])
        # "1번…말소"가 등기목적 칸 왼쪽 끝(머리글보다 앞)에서 시작해도 순위번호 칸으로 가지 않는다
        cells = _line_cells(_to_boxes([box("2", 120, 200), box("1번근저당권설정등기말소", 210, 200, x1=500),
                                       box("근저당권자 가상은행", 1010, 200)]), cols, None)["cells"]
        self.assertEqual(cells["rank"], "2")
        self.assertEqual(cells["purpose"], "1번근저당권설정등기말소")
        self.assertEqual(cells["holder"], "근저당권자 가상은행")
        # 진하게 찍힌 "열 람 용" 글자의 굵은 세로 획이 가운데에 더 가까워도 얇은 테두리를 고른다 (PR #118 리뷰)
        d.rectangle([(488, 50), (500, 390)], fill="gray")  # 등기목적(-388)과 접(600-) 사이 가운데
        self.assertEqual(_header_cols(head, hm, _ink_mask(img, 200))[1:], cols[1:])
        # 테두리가 없으면(가상 사진) 예전처럼 머리글 왼쪽 끝을 쓴다
        self.assertEqual(_header_cols(head, hm, None)[1][0], head[1].x0)

    def test_fixes(self):
        self.assertEqual(fix_text("그저당귀설정"), "근저당권설정")
        self.assertEqual(fix_text("1번근저당권설정등기말쇠"), "1번근저당권설정등기말소")
        self.assertEqual(fix_text("58.01m'"), "58.01㎡")
        self.assertEqual(fix_text("제10층제1003호"), "제10층 제1003호")
        self.assertEqual(fix_text("근저당권자주식회사가상은행110111-0000001"), "근저당권자 주식회사가상은행 110111-0000001")

    def test_split_snaps_to_boundary(self):
        t = "1번근저당권설정등기말소 2023년9월12일"
        self.assertEqual(t[:_snap(t, 10, 0)], "1번근저당권설정등기말소")
        b = Box(t, 0, 0, len(t) * 10, 20, 0.99)
        parts = _split_box(b, [100])
        self.assertEqual([p.text.strip() for p in parts], ["1번근저당권설정등기말소", "2023년9월12일"])
        # 1글자만 삐져나온 것은 자르지 않는다
        self.assertEqual(len(_split_box(Box("근저당권설정", 0, 0, 60, 20, 0.99), [55])), 1)

    @unittest.skipUnless(HAVE_PIL, "numpy 없음")
    def test_tilted_rule_found(self):
        # 기울기 보정 뒤에도 1픽셀 두께 테두리가 표 너비에 걸쳐 4픽셀 내려가면 (실등기부 상계 사진)
        # 한 줄로만 보면 선의 일부만 잡혀 테두리를 놓치고 행이 뭉친다
        import numpy as np

        from document.registry.ocr_reader import _rule_ys

        mask = np.zeros((200, 1300), dtype=bool)
        for x in range(100, 1300):
            mask[100 + (x - 100) * 4 // 1200, x] = True
        cols = [(100.0, "rank"), (300.0, "purpose"), (600.0, "receipt"), (800.0, "cause"), (1200.0, "holder")]
        self.assertEqual(len(_rule_ys(mask, cols)), 1)
        # 글자 줄처럼 듬성듬성한 잉크는 테두리가 아니다
        text = np.zeros((200, 1300), dtype=bool)
        text[100:104, 100:1300:3] = True
        self.assertEqual(_rule_ys(text, cols), [])



@unittest.skipUnless(HAVE_PIL, "Pillow·numpy 없음")
class SidewaysTest(unittest.TestCase):
    """90도 누운 사진: 글자 상자가 대부분 세로로 길면 왼쪽·오른쪽으로 돌려 읽고 바로 선 쪽을 고른다."""

    @staticmethod
    def boxes(vertical: bool, score: float, n: int = 10):
        w, h = (20, 120) if vertical else (120, 20)
        return [(f"글자{i}", [(0, i * 200), (w, i * 200), (w, i * 200 + h), (0, i * 200 + h)], score) for i in range(n)]

    def make_ocr(self):
        # 왼쪽 위 검은 점이 오른쪽 위로 가면(시계 방향 90도) 바로 선 그림으로 친다
        calls = []

        def ocr(arr):
            calls.append(arr.shape)
            h, w = arr.shape[:2]
            if arr[0, w - 1].sum() == 0 and arr[h - 1, 0].sum() != 0 and h < w:
                return self.boxes(False, 0.95)
            return self.boxes(True, 0.6)

        return ocr, calls

    def image(self):
        img = Image.new("RGB", (300, 400), "white")
        img.putpixel((0, 0), (0, 0, 0))
        return img

    def test_sideways_photo_is_turned_upright(self):
        from document.contract.reader import upright

        ocr, calls = self.make_ocr()
        img, items = upright(self.image(), ocr)
        self.assertEqual(img.size, (400, 300))
        self.assertEqual(img.getpixel((399, 0)), (0, 0, 0))
        self.assertTrue(all(s == 0.95 for _t, _p, s in items))
        self.assertEqual(len(calls), 3)  # 원래 그림 + 두 방향

    def test_upright_photo_is_read_once(self):
        from document.contract.reader import is_sideways, upright

        calls = []

        def ocr(arr):
            calls.append(arr.shape)
            return self.boxes(False, 0.95) + [("1", [(0, 0), (5, 0), (5, 20), (0, 20)], 0.99)] * 5

        img = self.image()
        out, _items = upright(img, ocr)
        self.assertIs(out, img)
        self.assertEqual(len(calls), 1)
        self.assertFalse(is_sideways(self.boxes(True, 0.9, n=7)))  # 상자가 너무 적으면 판단하지 않음


@unittest.skipUnless(HAVE_OCR and HAVE_PIL and FONT, "rapidocr·onnxruntime·pdfplumber·reportlab 또는 한글 글꼴 없음")
class RealOcrTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fake_photo import images_to_pdf, pdf_to_photos, to_jpeg
        import io

        pdf = make_pdf(sample_pages(), font_path=FONT)
        cls.text = analyze_registry(pdf, today=TODAY)
        photos = pdf_to_photos(io.BytesIO(pdf), angle=2.0, noise=12, blur=0.8)
        cls.photo = analyze_registry([to_jpeg(p) for p in photos], today=TODAY)
        cls.scan = analyze_registry(images_to_pdf(photos), today=TODAY)
        # 휴대폰을 옆으로 들고 찍은 사진: 쪽마다 왼쪽·오른쪽으로 번갈아 90도 눕힌다
        sideways = [p.rotate(90 if i % 2 == 0 else -90, expand=True) for i, p in enumerate(photos)]
        cls.sideways = analyze_registry([to_jpeg(p) for p in sideways], today=TODAY)
        # 0.5도(DESKEW_MIN_DEGREES) 미만으로 기운 사진은 바로 세우지 않아 기울기가 그대로 남는다.
        # PC(OCR 버전)에 따라 테두리를 못 찾던 코드도 결과는 맞을 수 있어, 두 화질로 보고 찾은 테두리 수도 따로 센다
        cls.slight, cls.slight_rules = {}, {}
        for name, kw in (("선명", {"noise": 0, "blur": 0}), ("흐림·노이즈", {"noise": 12, "blur": 0.8})):
            images = [to_jpeg(p) for p in pdf_to_photos(io.BytesIO(pdf), angle=0.3, **kw)]
            counts = []

            def spy(mask, cols, counts=counts):
                ys = rule_ys(mask, cols)
                counts.append(len(ys))
                return ys

            rule_ys = ocr_reader._rule_ys
            with mock.patch.object(ocr_reader, "_rule_ys", spy):
                cls.slight[name] = analyze_registry(images, today=TODAY)
            cls.slight_rules[name] = counts

    @staticmethod
    def key(r):
        act = sorted((e["section"], e["rank"], e["kind"], e["amount"], e["holder"])
                     for e in r["detail"]["entries"] if e["status"] == "active")
        return act, r["senior_amount_used"], sorted(f["code"] for f in r["flags"])

    def check(self, r):
        self.assertEqual(r["data_status_item"]["status"], "ok", r["data_status_item"])
        self.assertEqual(r["registry_card"]["read_method"], "ocr")
        self.assertEqual(self.key(r), self.key(self.text))
        n_cancel = lambda x: x["registry_card"]["counts"]["cancelled"]  # noqa: E731
        self.assertEqual(n_cancel(r), n_cancel(self.text))

    def test_photo_matches_text_layer(self):
        self.check(self.photo)

    def test_scanned_pdf_matches_text_layer(self):
        self.check(self.scan)

    def test_sideways_photo_matches_text_layer(self):
        self.check(self.sideways)

    def test_slightly_tilted_photo_matches_text_layer(self):
        for name, r in self.slight.items():
            with self.subTest(name):
                self.check(r)

    def test_slightly_tilted_photo_finds_rules(self):
        for name, counts in self.slight_rules.items():
            with self.subTest(name):
                self.assertTrue(counts)
                self.assertGreaterEqual(min(counts), 1, counts)


if __name__ == "__main__":
    unittest.main()
