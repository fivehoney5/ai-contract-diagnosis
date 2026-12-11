import json
import unittest
from pathlib import Path

from ai.corpus_search import KNOWLEDGE_BASE, _read_records, _search_terms, search_public_corpus
from ai.evaluate_retrieval import measure
from ai.registry_evidence import _tokens


class RetrievalVariants(unittest.TestCase):
    def test_variant_groups_and_search_floor(self):
        folder = Path(__file__).resolve().parents[1] / "eval"
        valid = {record.id for record in _read_records(KNOWLEDGE_BASE, "law")}
        seen = set()
        labels = None
        for name, minimum in (("extension", 12), ("plain", 12), ("check", 9)):
            cases = json.loads((folder / f"retrieval_{name}_cases.json").read_text(encoding="utf-8"))
            self.assertEqual(len(cases), 12)
            group = {}
            for case in cases:
                self.assertNotIn(case["query"], seen)
                seen.add(case["query"])
                self.assertEqual(case["source_type"], "law")
                self.assertTrue(set(case["expected_ids"]) <= valid)
                group[case["id"].split("-", 1)[1]] = case["expected_ids"]
            self.assertEqual(len(group), 12)
            if labels is None:
                labels = group
            self.assertEqual(group, labels)
            result = measure(cases, lambda kind, query, k: [
                r.id for r in search_public_corpus(query, source_type=kind, limit=k)
            ], limit=3)
            self.assertGreaterEqual(result["hit_rate"], minimum / 12)

    def test_unrelated_topics_do_not_expand(self):
        for query in ("1년과 2년 중 예금 금리가 더 높은 것은?", "은행에서 먼저 받는 서류", "임대인", "월세"):
            self.assertEqual(_search_terms(query, "law"), _tokens(query))
