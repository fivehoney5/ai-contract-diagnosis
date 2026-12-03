"""신호별 쉬운 한 문장(flags[].message) 테스트."""

import unittest

from document.risk.messages import MESSAGES, flag_message

# document/registry, document/price, document/risk가 내는 신호 코드 전체 (docs/risk-rules.md)
ALL_CODES = {
    "JEONSE_RATIO_HIGH", "SENIOR_BURDEN_HIGH", "NO_BUILDING_TRADES", "PRICE_INFLATION_SUSPECTED",
    "NON_RESIDENTIAL", "UNIT_PURPOSE_CHECK_NEEDED", "VIOLATION_BUILDING_CHECK_NEEDED",
    "OWNERSHIP_RESTRICTED", "PROVISIONAL_REGISTRATION", "TRUST_REGISTERED", "LEASE_RIGHT_REGISTERED",
    "JEONSE_RIGHT_EXISTS", "SENIOR_AMOUNT_UNREADABLE", "LAND_RIGHT_CHECK_NEEDED", "STRIKE_WITHOUT_CANCEL_ENTRY",
    "REGISTRY_OUTDATED", "REGISTRY_ADDRESS_MISMATCH", "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED",
    "TITLE_SECTION_CHECK_NEEDED", "SPECIAL_TERMS_CHECK_NEEDED",
}


def flag(code, value=None):
    return {"code": code, "level": "주의", "value": value, "threshold": None, "source": "근거"}


class MessageTest(unittest.TestCase):
    def test_every_code_has_one_plain_sentence(self):
        self.assertEqual(set(MESSAGES), ALL_CODES)
        for code in ALL_CODES:
            for value in (None, 0.83, 2):
                m = flag_message(flag(code, value))
                self.assertTrue(m.endswith("요."), (code, m))
                self.assertEqual(m.count("."), 1, (code, m))  # 한 문장

    def test_numbers_go_into_sentence(self):
        self.assertEqual(flag_message(flag("JEONSE_RATIO_HIGH", 0.83)),
                         "보증금이 집값의 83%라서, 집이 경매로 넘어가면 보증금을 다 돌려받지 못할 수 있어요.")
        self.assertIn("집값의 85%", flag_message(flag("SENIOR_BURDEN_HIGH", 0.8512)))
        self.assertIn("42% 비싸서", flag_message(flag("PRICE_INFLATION_SUSPECTED", 0.42)))
        self.assertIn("(2건)", flag_message(flag("OWNERSHIP_RESTRICTED", 2)))
        self.assertIn("45일", flag_message(flag("REGISTRY_OUTDATED", 45)))

    def test_missing_value_still_reads(self):
        self.assertEqual(flag_message(flag("JEONSE_RATIO_HIGH")),
                         "보증금이 집값에 비해 높아서, 집이 경매로 넘어가면 보증금을 다 돌려받지 못할 수 있어요.")

    def test_unknown_code_is_none(self):
        self.assertIsNone(flag_message(flag("NEW_CODE")))

    def test_message_given_by_flag_is_kept(self):
        self.assertEqual(flag_message(dict(flag("REGISTRY_ADDRESS_MISMATCH"), message="원래 문장")), "원래 문장")


if __name__ == "__main__":
    unittest.main()
