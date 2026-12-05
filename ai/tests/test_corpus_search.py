import unittest

from ai.corpus_search import KNOWLEDGE_BASE, _read_records, search_public_corpus


CASES = (
    ("law", "확정일자 부여현황 다른 세대 보증금 임대차 정보제공", "law:001248:제3조의6"),
    ("law", "확정일자 부여현황 다른 세대 보증금 임대차 정보제공", "law:004950:제6조"),
    ("qna", "새로운 세입자가 들어오면 보증금을 돌려준다고 합니다", "qna:2464"),
    ("law", "임차권등기명령 보증금 반환", "law:001248:제3조의3"),
    ("qna", "묵시적 갱신 계약갱신 임대인 임차인 갱신 의사", "qna:2472"),
    ("law", "전세사기피해자 결정 요건", "law:014450:제3조"),
    ("law", "소액임차인 최우선변제 일정액 범위", "law:004950:제10조"),
)


class CorpusSearchTests(unittest.TestCase):
    def test_all_committed_collections_are_read(self):
        for source_type, minimum_count in (("law", 252), ("qna", 95)):
            with self.subTest(source_type=source_type):
                records = _read_records(KNOWLEDGE_BASE, source_type)
                self.assertGreaterEqual(len(records), minimum_count)
                self.assertEqual(len(records), len({record.id for record in records}))

    def test_expected_public_sources_appear_in_top_three(self):
        for source_type, query, expected_id in CASES:
            with self.subTest(source_type=source_type, query=query, expected=expected_id):
                results = search_public_corpus(query, source_type=source_type, limit=3)
                self.assertIn(expected_id, [item.id for item in results])
                self.assertTrue(all(
                    item.source_type == source_type and item.url.startswith("https://")
                    for item in results
                ))

    def test_empty_unmatched_and_zero_limit_queries(self):
        for query, limit in (("", 3), ("🧪", 3), ("qqqqqqqqqq", 3), ("보증금", 0)):
            with self.subTest(query=query, limit=limit):
                self.assertEqual(search_public_corpus(query, source_type="law", limit=limit), [])

    def test_colloquial_deposit_return_search(self):
        for query in (
            "집주인이 다음 사람과 계약을 해야 제 돈을 돌려준대요.",
            "새 세입자가 들어와야 돈을 돌려준다고 하는데요.",
        ):
            with self.subTest(query=query):
                hits = search_public_corpus(query, source_type="qna", limit=3)
                self.assertIn("qna:2464", [item.id for item in hits])

    def test_colloquial_housing_questions_find_expected_sources(self):
        cases = (
            ("qna", "계약이 끝났는데 서로 아무 말이 없었어요.", "qna:2472"),
            ("qna", "전세금을 올렸는데 늘어난 금액도 먼저 보호받나요?", "qna:2475"),
            ("law", "서명 전에 집주인의 체납과 보증금 정보를 어디서 확인하나요?", "law:001248:제3조의7"),
            ("law", "계약 만료 후 보증금을 못 받아 법원에 신청하려고 해요.", "law:001248:제3조의3"),
        )
        for kind, query, expected in cases:
            with self.subTest(query=query):
                hits = search_public_corpus(query, source_type=kind, limit=3)
                self.assertIn(expected, [item.id for item in hits])

    def test_last_hug_incidents_are_searchable(self):
        cases = (
            ("중개사 월세 매물을 전세로 계약", "broker-rent-as-jeonse"),
            ("기존 세입자 퇴거 이중계약", "overlapping-leases"),
            ("계약 종료 보증금 미반환 내용증명 지급명령", "deposit-not-returned"),
            ("브로커 명의 대여 전세금안심대출보증", "broker-guarantee-fraud"),
        )
        for query, expected in cases:
            with self.subTest(query=query):
                hits = search_public_corpus(query, source_type="incident", limit=3)
                self.assertIn(f"incident:hug:{expected}", [hit.id for hit in hits])
        records = _read_records(KNOWLEDGE_BASE, "incident")
        self.assertGreaterEqual(sum(record.id.startswith("incident:hug:") for record in records), 13)

    def test_invalid_collection(self):
        with self.assertRaises(ValueError):
            search_public_corpus("보증금", source_type="unknown")
