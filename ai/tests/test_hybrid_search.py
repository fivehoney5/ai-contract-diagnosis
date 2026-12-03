import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ai.hybrid_search import HybridSearch


class HybridSearchTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        folder = self.root / "qna"
        folder.mkdir()
        records = [
            {"id": "qna:exact", "question": "반환 시점", "answer": "일반 반환 안내"},
            {"id": "qna:semantic", "question": "전출", "answer": "이사를 갈 때 권리 보전"},
            {"id": "qna:other", "question": "재계약", "answer": "기간 연장"},
        ]
        (folder / "qna.jsonl").write_text("\n".join(
            json.dumps({**item, "source_type": "qna", "url": "https://example.test/" + item["id"]})
            for item in records
        ), encoding="utf-8")
        self.encoder_calls = []

    def encode(self, texts):
        self.encoder_calls.append(list(texts))
        return [[1, 0] if "전출" in text or text == "이전" else [0, 1] for text in texts]

    def test_dense_search_finds_result_without_token_overlap(self):
        engine = HybridSearch(self.encode, source_type="qna", root=self.root)
        self.assertEqual(engine.search("이전", limit=1)[0].id, "qna:semantic")
        self.assertEqual(engine.search("이전", limit=1)[0].id, "qna:semantic")
        self.assertEqual([len(call) for call in self.encoder_calls], [3, 1, 1])

    def test_fusion_and_optional_rerank(self):
        engine = HybridSearch(self.encode, source_type="qna", root=self.root)
        baseline = engine.search("반환 시점", limit=2)
        self.assertEqual(baseline[0].id, "qna:exact")

        def rerank(pairs):
            self.assertTrue(all(query == "반환 시점" for query, _ in pairs))
            return [int("전출" in text) for _, text in pairs]

        self.assertEqual(engine.search("반환 시점", limit=1, rerank=rerank)[0].id, "qna:semantic")

    def test_blank_query_and_bad_embeddings(self):
        engine = HybridSearch(self.encode, source_type="qna", root=self.root)
        self.assertEqual(engine.search(" "), [])
        self.assertEqual(len(self.encoder_calls), 1)
        with self.assertRaises(ValueError):
            HybridSearch(lambda texts: [[0, 0]] * len(texts), source_type="qna", root=self.root)
