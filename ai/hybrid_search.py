"""Local dense retrieval and reciprocal rank fusion for the public corpus."""

import argparse
import json
import math
import sys
from pathlib import Path

from .corpus_search import COLLECTIONS, KNOWLEDGE_BASE, _read_records, search_public_corpus

MODEL = "BAAI/bge-m3"
RERANKER = "BAAI/bge-reranker-v2-m3"


def _unit(vector):
    length = math.hypot(*vector)
    if not length or not math.isfinite(length):
        raise ValueError("embedding must be finite and nonzero")
    return tuple(value / length for value in vector)


def _fuse(*rankings):
    scores = {}
    for ranking in rankings:
        for position, record_id in enumerate(ranking, 1):
            scores[record_id] = scores.get(record_id, 0) + 1 / (60 + position)
    return sorted(scores, key=lambda record_id: (-scores[record_id], record_id))


class HybridSearch:
    def __init__(self, encode, *, source_type, root=KNOWLEDGE_BASE):
        self.encode = encode
        self.source_type = source_type
        self.root = Path(root)
        self.records = _read_records(self.root, source_type)
        self.by_id = {record.id: record for record in self.records}
        self.passages = {record.id: f"{record.title}\n{record.text}" for record in self.records}
        self.vectors = [_unit(vector) for vector in encode(list(self.passages.values()))] if self.records else []
        if len(self.vectors) != len(self.records):
            raise ValueError("encoder must return one embedding per record")

    def search(self, query, *, limit=5, rerank=None):
        if not query.strip() or limit <= 0 or not self.records:
            return []
        candidate_count = max(20, limit)
        keyword = search_public_corpus(
            query, source_type=self.source_type, root=self.root, limit=candidate_count,
        )
        query_vector, = self.encode([query])
        unit_query = _unit(query_vector)
        dense = sorted(
            ((math.fsum(a * b for a, b in zip(unit_query, vector, strict=True)), record.id)
             for record, vector in zip(self.records, self.vectors, strict=True)),
            key=lambda item: (-item[0], item[1]),
        )
        candidates = _fuse([item.id for item in keyword], [record_id for _, record_id in dense[:candidate_count]])
        if rerank is not None:
            scores = rerank([(query, self.passages[record_id]) for record_id in candidates])
            candidates = [record_id for record_id, _ in sorted(
                zip(candidates, scores, strict=True), key=lambda item: -item[1],
            )]
        return [self.by_id[record_id] for record_id in candidates[:limit]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_type", choices=COLLECTIONS)
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--rerank", action="store_true")
    args = parser.parse_args()
    try:
        from sentence_transformers import CrossEncoder, SentenceTransformer
    except ImportError:
        parser.error("Install sentence-transformers to run the local models.")
    encoder = SentenceTransformer(MODEL)
    rerank = CrossEncoder(RERANKER).predict if args.rerank else None
    keyword = search_public_corpus(args.query, source_type=args.source_type, limit=args.limit)
    hybrid = HybridSearch(encoder.encode, source_type=args.source_type)
    results = hybrid.search(args.query, limit=args.limit, rerank=rerank)
    output = {
        name: [{"id": item.id, "title": item.title, "url": item.url} for item in items]
        for name, items in (("bm25", keyword), ("hybrid_reranked" if args.rerank else "hybrid", results))
    }
    sys.stdout.buffer.write((json.dumps(output, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
