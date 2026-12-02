import unittest

from ai.report_cards import build_report, enrich_analysis_result


class AdditionalRegistryCardTests(unittest.TestCase):
    def test_restriction_count_and_missing_evidence(self):
        for count in (2, None, 0):
            sample = {"analysis_id": "demo", "grade": "위험", "flags": [
                {"code": "OWNERSHIP_RESTRICTED", "level": "위험", "value": count},
            ]}
            card = build_report(sample, restriction_guides=[])["report_cards"][0]
            self.assertEqual(card["evidence"], [])
            if count == 2:
                self.assertIn("2건", card["description"])
            else:
                self.assertNotIn("건", card["description"])

    def test_lease_right_uses_its_own_evidence_and_keeps_signal(self):
        sample = {"analysis_id": "demo", "grade": "위험", "flags": [
            {"code": "LEASE_RIGHT_REGISTERED", "level": "위험", "value": 1},
            {"code": "OWNERSHIP_RESTRICTED", "level": "위험", "value": 2},
        ]}
        result = enrich_analysis_result(sample)
        self.assertEqual(result["grade"], sample["grade"])
        self.assertEqual(result["flags"], sample["flags"])
        lease, restriction = result["report_cards"]
        self.assertEqual([item["id"] for item in lease["evidence"]], ["guide:hug:lease-right", "law:001248:제3조의3", "qna:5313"])
        self.assertEqual([item["id"] for item in restriction["evidence"]], ["guide:hug:ownership-restriction"])
