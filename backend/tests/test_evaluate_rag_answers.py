import argparse
import unittest
from types import SimpleNamespace

from app.services.evaluate_rag_answers import DEFAULT_EVAL_TIMEOUT, _positive_timeout, compare_answers


class AnswerEvaluationTests(unittest.TestCase):
    def test_pairs_share_question_and_only_rag_receives_sources(self):
        cases = [{"id": "demo", "query": "공개 질문", "source_type": "law", "expected_ids": ["law:1"]}]
        calls = []

        def retrieve(query, *, source_type, limit):
            self.assertEqual((query, source_type, limit), ("공개 질문", "law", 3))
            return [SimpleNamespace(id="law:1", title="공개 법령", text="공개 본문")]

        def generate(query, evidence):
            calls.append((query, evidence))
            return {"answer": "시연 답변", "citations": ["law:1", "unknown", "law:1"]}

        row, = compare_answers(cases, retrieve=retrieve, generate=generate)
        self.assertEqual(calls[0], ("공개 질문", []))
        self.assertEqual(calls[1][1][0]["id"], "law:1")
        self.assertEqual(row["rag"]["expected_cited_ids"], ["law:1"])
        self.assertEqual(row["rag"]["out_of_context_ids"], ["unknown"])

    def test_one_invalid_answer_does_not_discard_the_other(self):
        cases = [{"id": "demo", "query": "공개 질문", "source_type": "law", "expected_ids": ["law:1"]}]
        record = SimpleNamespace(id="law:1", title="출처", text="공개 본문")
        row, = compare_answers(
            cases, retrieve=lambda *_args, **_kwargs: [record],
            generate=lambda _q, docs: {"answer": "답변", "citations": ["law:1"]} if docs else None,
        )
        self.assertEqual((row["llm_only"]["status"], row["rag"]["status"]), ("failed", "ok"))

    def test_evaluation_timeout_default_and_override(self):
        self.assertEqual(DEFAULT_EVAL_TIMEOUT, 30)
        self.assertEqual(_positive_timeout("45"), 45)
        for value in ("0", "-1", "inf", "nan"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                _positive_timeout(value)
