"""Evaluate synthetic registry rows through the risk grading pipeline."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import sys
from unittest.mock import patch

from .grader import build_analysis_result
from ..registry import analyze_registry
from ..registry.pdf_reader import RegistryDocument, Row

CASE_FILE = Path(__file__).with_name("evaluation_cases.json")
TODAY = date(2026, 12, 6)
ESTIMATED_PRICE = 100_000_000


def analyze_case(case):
    """Substitute only the document-reader boundary and the price lookup."""
    registry = None
    if not case.get("registry_missing"):
        header = "[집합건물]" if case.get("collective", True) else "[건물]"
        rows = [Row("gap", None, {"rank": "1", "purpose": "소유권보존"}, 0, 1)]
        for section, rank, purpose, *details in case["entries"]:
            holder, cause = (details + ["", ""])[:2]
            rows.append(Row(section, None, {
                "rank": rank, "purpose": purpose, "holder": holder, "cause": cause,
            }, 0, 1))
        issued = date.fromisoformat(case.get("issued", TODAY.isoformat()))
        issued_text = f"열람일시 : {issued.year}년{issued.month}월{issued.day}일 10시00분00초"
        doc = RegistryDocument(rows, header, issued_text, 1)
        with patch("document.registry.analysis_result._read", return_value=(doc, None)):
            registry = analyze_registry(b"", today=TODAY)

    return build_case_result(case, registry)


def build_case_result(case, registry, special_terms=None):
    price = None
    if not case.get("price_missing"):
        price = {
            "data_status_item": {"part": "price", "status": "ok", "reason_code": None, "reason": None},
            "price_card": {
                "deposit": case["deposit"], "estimated_price": ESTIMATED_PRICE,
                "confidence": case.get("confidence", "높음"),
            },
        }
    return build_analysis_result(
        price=price, registry=registry, special_terms=special_terms,
        analysis_id=case["id"], analyzed_at=f"{TODAY}T12:00:00+09:00",
        other_tenant_deposits=case.get("other_tenant_deposits"),
    )


def evaluate(cases, *, analyzer=analyze_case):
    """Micro-average expected caution/danger flags; track overall grades separately."""
    if not cases or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Expected nonempty cases with unique IDs")
    counts = Counter()
    rows = []
    for case in cases:
        result = analyzer(case)
        expected = set(case["expected"]["flags"])
        predicted = {flag["code"] for flag in result["flags"] if flag["level"] in {"주의", "위험"}}
        grade_ok = result["grade"] == case["expected"]["grade"]
        counts["grade_matches"] += grade_ok
        counts["true_positive"] += len(expected & predicted)
        counts["false_positive"] += len(predicted - expected)
        counts["false_negative"] += len(expected - predicted)
        rows.append({
            "id": case["id"], "expected_grade": case["expected"]["grade"], "grade": result["grade"],
            "missing_flags": sorted(expected - predicted), "unexpected_flags": sorted(predicted - expected),
        })

    tp, fp, fn = (counts[key] for key in ("true_positive", "false_positive", "false_negative"))
    return {
        "cases": len(rows), "grade_matches": counts["grade_matches"],
        "true_positive": tp, "false_positive": fp, "false_negative": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "results": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=CASE_FILE)
    args = parser.parse_args()
    report = evaluate(json.loads(args.cases.read_text(encoding="utf-8")))
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return int(report["grade_matches"] != report["cases"] or bool(report["false_positive"] or report["false_negative"]))


if __name__ == "__main__":
    raise SystemExit(main())
