"""Compare public-evidence retrieval methods on labeled questions."""

import argparse
import json
import sys
from pathlib import Path
from statistics import mean

from .corpus_search import COLLECTIONS, KNOWLEDGE_BASE, _read_records, search_public_corpus
from .hybrid_search import HybridSearch, MODEL, RERANKER

DEFAULT_CASES = Path(__file__).with_name("eval") / "retrieval_cases.json"


def measure(cases, retrieve, *, limit):
    if not cases or limit <= 0:
        raise ValueError("expected at least one case and a positive result limit")
    rows = []
    for case in cases:
        relevant = set(case["expected_ids"])
        if not relevant:
            raise ValueError(f"{case['id']}: no expected evidence IDs")
        ranked = list(dict.fromkeys(retrieve(case["source_type"], case["query"], limit)))[:limit]
        ranks = [rank for rank, record_id in enumerate(ranked, 1) if record_id in relevant]
        rows.append({
            "id": case["id"],
            "retrieved_ids": ranked,
            "expected_ids": sorted(relevant),
            "first_relevant_rank": ranks[0] if ranks else None,
            "recall": len(ranks) / len(relevant),
        })
    first_ranks = [row["first_relevant_rank"] for row in rows]
    return {
        "cases": len(rows),
        "k": limit,
        "hit_rate": mean(rank is not None for rank in first_ranks),
        "mean_reciprocal_rank": mean(1 / rank if rank else 0 for rank in first_ranks),
        "mean_recall": mean(row["recall"] for row in rows),
        "results": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--hybrid", action="store_true")
    parser.add_argument("--rerank", action="store_true")
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    ids_by_type = {
        kind: {record.id for record in _read_records(KNOWLEDGE_BASE, kind)} for kind in COLLECTIONS
    }
    for case in cases:
        missing = set(case["expected_ids"]) - ids_by_type.get(case["source_type"], set())
        if missing:
            parser.error(f"{case['id']}: expected IDs missing from the source collection: {sorted(missing)}")

    def keyword(kind, query, limit):
        return [r.id for r in search_public_corpus(query, source_type=kind, limit=limit)]

    reports = {"bm25": measure(cases, keyword, limit=args.limit)}
    if args.hybrid or args.rerank:
        try:
            from sentence_transformers import CrossEncoder, SentenceTransformer
        except ImportError:
            parser.error("Install sentence-transformers to run the local models.")
        encoder = SentenceTransformer(MODEL)
        indexes = {
            kind: HybridSearch(encoder.encode, source_type=kind) for kind in {c["source_type"] for c in cases}
        }

        def hybrid(kind, query, limit):
            return [r.id for r in indexes[kind].search(query, limit=limit)]

        reports["hybrid"] = measure(cases, hybrid, limit=args.limit)
        if args.rerank:
            rerank = CrossEncoder(RERANKER).predict

            def reranked(kind, query, limit):
                return [r.id for r in indexes[kind].search(query, limit=limit, rerank=rerank)]

            reports["hybrid_reranked"] = measure(cases, reranked, limit=args.limit)

    sys.stdout.buffer.write((json.dumps(reports, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
