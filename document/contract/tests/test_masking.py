"""개인정보 마스킹 테스트. 모두 지어낸 값이다. 실행: python -m unittest discover -s document/contract/tests -v"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from document.contract import mask_special_terms, mask_text, party_names  # noqa: E402


class MaskTextTest(unittest.TestCase):
    def m(self, text, names=()):
        counts = {}
        return mask_text(text, list(names), counts), counts

    def test_resident_no_phone_email(self):
        out, c = self.m("임차인 주민번호 980715-2345678, 연락처 010-0000-5678 / 02-123-4567, a.b@example.com")
        self.assertNotIn("2345678", out)
        self.assertNotIn("5678", out)
        self.assertNotIn("4567", out)
        self.assertNotIn("example", out)
        self.assertEqual(c, {"resident_no": 1, "phone": 2, "email": 1})

    def test_account_but_not_dates_or_amounts(self):
        out, c = self.m("보증금 360,000,000원은 2027-01-29까지 계좌 110-123-456789로 보낸다. 제3조의6 제3항")
        self.assertIn("[계좌번호]", out)
        self.assertIn("360,000,000원", out)
        self.assertIn("2027-01-29", out)
        self.assertIn("제3조의6", out)
        self.assertEqual(c, {"account": 1})

    def test_plain_mobile(self):
        out, _ = self.m("임대인 연락처 01012345678")
        self.assertEqual(out, "임대인 연락처 ***-****-****")

    def test_names(self):
        out, c = self.m("임차인 이하늘은 임대인 김가람에게 통지한다.", ["이하늘", "김가람"])
        self.assertEqual(out, "임차인 ***은 임대인 ***에게 통지한다.")
        self.assertEqual(c, {"name": 2})

    def test_none(self):
        self.assertIsNone(mask_text(None, [], {}))


class ResidualRiskTest(unittest.TestCase):
    """리뷰 반영: masked와 별개로 주소·이름이 남으면 외부 전송을 막는다."""

    def test_address_left(self):
        from document.contract.masking import residual_risks
        for t in ("동일로 1414로 우편을 보낸다", "101동 707호", "상계동 123-4번지", "1203호에 거주한다"):
            self.assertEqual(residual_risks(t), ["ADDRESS"], t)

    def test_city_level_is_not_detail_address(self):
        # 팀 합의: 상세 주소만 가린다. 시·도와 시·군·구는 남아도 외부 전송을 막지 않는다
        from document.contract.masking import residual_risks
        self.assertEqual(residual_risks("임차인은 서울특별시 노원구로 전입한다"), [])

    def test_name_only_in_terms(self):
        from document.contract.masking import residual_risks
        self.assertEqual(residual_risks("임차인 홍길동은 반려동물을 기르지 않는다."), ["POSSIBLE_NAME"])

    def test_no_false_alarm(self):
        from document.contract.masking import residual_risks
        for t in ("보증금으로 1,000만원을 낸다.", "임대인은임차인에게 통지한다.", "임대인 또는 임차인은 해지할 수 있다.",
                  "임차인 본인이 거주한다.", "최대 6개월까지 유예한다.", "제3조의6 제3항", "임차인 ***은 통지한다."):
            self.assertEqual(residual_risks(t), [], t)

    def test_result_flag(self):
        base = {"base_terms": [], "custom_terms": [], "masked": False}
        ok = mask_special_terms(dict(base, section_text="1. 반려동물을 기르지 않는다."), [], is_demo_data=True)
        self.assertTrue(ok["masked"])
        self.assertTrue(ok["external_send_allowed"])
        bad = mask_special_terms(dict(base, section_text="1. 임차인 홍길동은 마들로 999에 산다."), [], is_demo_data=True)
        self.assertTrue(bad["masked"])  # 마스킹은 했지만
        self.assertFalse(bad["external_send_allowed"])  # 외부로는 보내지 않는다
        # 주소는 외부로 보낼 때 가리므로 남은 위험은 이름뿐
        self.assertEqual(bad["masking"]["residual_risks"], ["POSSIBLE_NAME"])
        self.assertEqual(bad["masking"]["external_address_masked"], 1)
        self.assertEqual(bad["masking"]["external_send_blocked_by"], "RESIDUAL_RISK")

    def test_real_document_blocked_by_default(self):
        # 리뷰 반영: OCR이 붙여 읽은 이름("임차인홍길동은")은 규칙으로 못 잡으므로 실제 계약서는 기본 차단
        base = {"base_terms": [], "custom_terms": [], "masked": False}
        r = mask_special_terms(dict(base, section_text="1. 임차인홍길동은 반려동물을 기르지 않는다."), [])
        self.assertEqual(r["masking"]["residual_risks"], [])  # 규칙으로는 못 잡지만
        self.assertFalse(r["external_send_allowed"])  # 실제 계약서라 보내지 않는다
        self.assertEqual(r["masking"]["external_send_blocked_by"], "REAL_DOCUMENT")
        self.assertFalse(r["masking"]["is_demo_data"])


class MaskAddressTest(unittest.TestCase):
    """팀 합의: 외부 LLM에 넘기는 특약 텍스트에서만 상세 주소를 가린다."""

    def test_detail_address(self):
        from document.contract import mask_address
        cases = {
            "서울특별시 노원구 동일로 1414, 101동 707호": "서울특별시 노원구 동일로 [번호], [동·호수]",
            "상계동 123-4번지에 있는 주택": "상계동 [번지]에 있는 주택",
            "상계동 산12번지": "상계동 [번지]",
            "마들로12길 34-5 주택": "마들로12길 [번호] 주택",
            "1203호에 거주한다": "[호수]에 거주한다",
            # 리뷰 반영: - 없는 지번, 숫자 뒤 "건물"
            "상계동 720 가상아파트": "상계동 [번지] 가상아파트",
            "하계동 12 소재 주택": "하계동 [번지] 소재 주택",
            "동일로 1414 건물의 근저당": "동일로 [번호] 건물의 근저당",
            "종로1가 12 주택": "종로1가 [번지] 주택",
        }
        for src, want in cases.items():
            counts = {}
            self.assertEqual(mask_address(src, counts), want, src)
            self.assertGreaterEqual(counts["address"], 1)

    def test_not_address(self):
        from document.contract import mask_address
        for t in ("보증금으로 1,000만원을 낸다.", "잔금일 기준으로 2027.1.29까지 말소한다.", "임대인으로 1개월 안에",
                  "제3조 제1호", "지하철 1호선", "2027-01-29", "최대 6개월까지 유예한다.", "임차인 ***은 통지한다.",
                  "상계동 3일 안에", "상계동 1층", "근저당 3건을 말소한다", "공동 2인", "상계동 2027.1.29"):
            self.assertEqual(mask_address(t), t, t)

    def test_review_sentences_block_send(self):
        # 리뷰 반영: 가리지 못한 주소가 남으면 안 되고, 가린 뒤에는 남은 위험이 없어야 한다
        from document.contract import external_llm_terms
        from document.contract.masking import residual_risks
        for t, want in (("1. 상계동 720 가상아파트를 인도한다.", "1. 상계동 [번지] 가상아파트를 인도한다."),
                        ("1. 하계동 12 소재 주택의 근저당을 말소한다.", "1. 하계동 [번지] 소재 주택의 근저당을 말소한다."),
                        ("1. 동일로 1414 건물의 근저당을 말소한다.", "1. 동일로 [번호] 건물의 근저당을 말소한다.")):
            self.assertEqual(residual_risks(t), ["ADDRESS"], t)
            base = {"extraction_status": "ok", "base_terms": [], "custom_terms": [], "masked": False, "section_text": t}
            r = mask_special_terms(base, [], is_demo_data=True)
            self.assertEqual(external_llm_terms(r)["section_text"], want)


class ExternalLlmTermsTest(unittest.TestCase):
    def result(self, text, *, demo=True):
        base = {"extraction_status": "ok", "base_terms": [], "masked": False, "section_text": text,
                "custom_terms_text": text, "custom_terms": [{"no": 1, "text": text}]}
        return mask_special_terms(base, [], is_demo_data=demo)

    def test_demo_address_masked_only_for_llm(self):
        from document.contract import external_llm_terms
        text = "1. 임대인은 동일로 1414 101동 707호의 근저당을 잔금일에 말소한다."
        r = self.result(text)
        self.assertTrue(r["external_send_allowed"])
        self.assertEqual(r["section_text"], text)  # 화면·서버용 텍스트는 주소 그대로
        out = external_llm_terms(r)
        want = "1. 임대인은 동일로 [번호] [동·호수]의 근저당을 잔금일에 말소한다."
        self.assertEqual(out["section_text"], want)
        self.assertEqual(out["custom_terms_text"], want)
        self.assertEqual(out["custom_terms"], [{"no": 1, "text": want}])

    def test_blocked_returns_none(self):
        from document.contract import external_llm_terms
        self.assertIsNone(external_llm_terms(self.result("1. 반려동물을 기르지 않는다.", demo=False)))  # 실제 계약서
        self.assertIsNone(external_llm_terms(self.result("1. 임차인 홍길동은 통지한다.")))  # 이름이 남음
        self.assertIsNone(external_llm_terms({"extraction_status": "failed", "external_send_allowed": True}))
        self.assertIsNone(external_llm_terms(None))

    def test_grader_block(self):
        from document.contract import external_llm_terms
        from document.risk.grader import special_terms_part
        r = self.result("1. 상계동 123-4번지 주택의 근저당을 말소한다.")
        _, st = special_terms_part(r)
        self.assertEqual(external_llm_terms(st)["section_text"], "1. 상계동 [번지] 주택의 근저당을 말소한다.")


class PartyNamesTest(unittest.TestCase):
    def test_from_party_table(self):
        lines = [
            "주민등록번호 650312-1234567 전 화 010-0000-1234 성 명 김가람 ㊞",
            "대 리 인 주소 주민등록번호 성 명",
            "성명: 이하늘",
            "대 표 박중개 서명 및 날인 ㊞",
        ]
        self.assertEqual(party_names(lines), ["김가람", "박중개", "이하늘"])


class MaskResultTest(unittest.TestCase):
    def test_all_text_fields(self):
        res = {
            "section_text": "① 확정일자\n※ 기타\n1. 임차인 이하늘(010-1111-2222)에게 알린다.",
            "custom_terms_text": "1. 임차인 이하늘(010-1111-2222)에게 알린다.",
            "base_terms": [{"no": 1, "text": "확정일자", "note": None}],
            "custom_terms": [{"no": 1, "text": "1. 임차인 이하늘(010-1111-2222)에게 알린다."}],
            "masked": False,
        }
        out = mask_special_terms(res, ["성 명 이하늘"], is_demo_data=True)
        self.assertTrue(out["masked"])
        for key in ("section_text", "custom_terms_text"):
            self.assertNotIn("이하늘", out[key])
            self.assertNotIn("2222", out[key])
        self.assertEqual(out["custom_terms"][0]["text"], "1. 임차인 ***(***-****-****)에게 알린다.")
        self.assertEqual(out["masking"]["counts"], {"phone": 1, "name": 1})
        self.assertTrue(out["external_send_allowed"])
        self.assertFalse(res["masked"])  # 원본은 바꾸지 않는다


if __name__ == "__main__":
    unittest.main()
