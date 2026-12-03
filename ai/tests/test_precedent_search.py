import unittest

from ai.corpus_search import KNOWLEDGE_BASE, _read_records, search_public_corpus


class PrecedentSearchTests(unittest.TestCase):
    def test_collected_cases_are_searchable(self):
        rows = _read_records(KNOWLEDGE_BASE, "precedent")
        self.assertGreaterEqual(len(rows), 41)
        hits = search_public_corpus("2024다326398 임차권등기 대항력", source_type="precedent", limit=5)
        target = next(record for record in hits if record.id == "prec:605771")
        self.assertIn("2024다326398", target.title)
        self.assertTrue(target.url.startswith("https://www.law.go.kr/"))
