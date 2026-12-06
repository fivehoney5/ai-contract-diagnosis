import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from document.risk.evaluate_cases import CASE_FILE
from document.risk.evaluate_documents import build_documents, evaluate_documents, require_pdf_font


class DocumentEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = json.loads(CASE_FILE.read_text(encoding="utf-8"))

    def test_catalog_has_a_contract_for_every_case_and_one_missing_registry(self):
        with patch("document.risk.evaluate_documents.make_pdf", return_value=b"%PDF-test"):
            pairs = [build_documents(case, "unused") for case in self.cases]
        self.assertEqual(len(pairs), 30)
        self.assertEqual(sum(registry is None for registry, _, _ in pairs), 1)
        self.assertTrue(all(contract and clause for _, contract, clause in pairs))

    def test_text_pdf_pipeline_for_all_cases(self):
        try:
            require_pdf_font()
        except (ImportError, RuntimeError) as exc:
            self.skipTest(str(exc))
        with TemporaryDirectory() as temp:
            results = evaluate_documents(self.cases, Path(temp))
            for row in results["results"]:
                with self.subTest(case=row["id"]):
                    self.assertIsNot(row["registry_read"], False)
                    self.assertTrue(row["contract_clause_matches"])
                    self.assertEqual(row["grade"], row["expected_grade"])
                    self.assertEqual(row["missing_flags"], [])
                    self.assertEqual(row["unexpected_flags"], [])
            self.assertEqual(results["registry_read"], 29)
            self.assertEqual(results["contract_matches"], 30)
