"""Search the collected public law articles and Q&A with local BM25."""
import argparse
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .registry_evidence import _tokens

KNOWLEDGE_BASE = Path(__file__).resolve().parents[1] / "data" / "knowledge_base"
COLLECTIONS = {"law": "laws", "qna": "qna", "case": "cases", "precedent": "precedents", "incident": "incidents", "template": "templates"}


@dataclass(frozen=True)
class Record:
    id: str
    source_type: str
    title: str
    text: str
    url: str


@dataclass
class Index:
    records: list[Record]
    counts: list[Counter]
    lengths: list[int]
    document_frequencies: Counter
    average_length: float

    @classmethod
    def build(cls, records, field):
        counts = [_tokens(getattr(record, field)) for record in records]
        lengths = [sum(count.values()) for count in counts]
        frequencies = Counter(term for count in counts for term in count)
        return cls(records, counts, lengths, frequencies, sum(lengths) / len(lengths) if lengths else 0)

    def score(self, terms):
        if not self.average_length:
            return [0.0] * len(self.records)
        weights = {
            term: math.log1p((len(self.records) - freq + 0.5) / (freq + 0.5))
            for term in terms
            if (freq := self.document_frequencies[term])
        }
        scores = []
        for count, length in zip(self.counts, self.lengths):
            norm = 1.2 * (0.25 + 0.75 * length / self.average_length)
            scores.append(sum(
                weight * count[term] * 2.2 / (count[term] + norm)
                for term, weight in weights.items() if term in count
            ))
        return scores


def _read_records(root, source_type):
    records = {}
    for path in sorted((root / COLLECTIONS[source_type]).glob("*.jsonl")):
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
                if source_type == "law":
                    title = f"{raw['law_name']} {raw['article']} {raw['article_title'] or ''}".strip()
                    body = raw["text"]
                elif source_type == "qna":
                    title, body = raw["question"], raw["answer"]
                elif source_type == "precedent":
                    title = f"{raw['case_no']} {raw['case_name']}"
                    body = raw["text"]
                else:
                    title, body = raw["title"], raw["text"]
                record_id, url = raw["id"], raw["url"]
                if not all(isinstance(value, str) and value.strip() for value in (record_id, title, body, url)):
                    raise ValueError("required text field is empty or invalid")
                if raw["source_type"] != source_type or not url.startswith("https://"):
                    raise ValueError("invalid source type or URL")
                if record_id in records:
                    raise ValueError(f"duplicate record ID: {record_id}")
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
            records[record_id] = Record(record_id, source_type, title, body, url)
    return list(records.values())


@lru_cache(maxsize=8)
def _indexes(root, source_type):
    records = _read_records(root, source_type)
    return Index.build(records, "title"), Index.build(records, "text")


_QUERY_EXPANSIONS = {
    "qna": (
        (
            r"(?:다음|새|새로운)\s*(?:사람|세입자|임차인)",
            r"(?:보증금|돈)(?:을|를|은|는)?\s*(?:안\s*)?(?:돌려|반환)",
            "새 세입자 임차인 입주 보증금 반환",
        ),
        (
            r"(?:기간|계약).{0,16}(?:끝|만료|다 됐)",
            r"(?:아무|서로|양쪽).{0,20}(?:얘기|말|연락|통지)",
            "묵시적 갱신 계약갱신 임대인 임차인",
        ),
        (
            r"(?:보증금|전세금|맡겨 놓은 돈).{0,12}(?:올|늘|증액)",
            r"(?:보호|먼저|우선)",
            "전세금 증액 증액분 우선변제권",
        ),
    ),
    "law": (
        (
            r"(?:사인|서명|계약)",
            r"(?:밀린 세금|납세|체납).{0,30}(?:보증금|임대차 정보)|(?:보증금|임대차 정보).{0,30}(?:밀린 세금|납세|체납)",
            "임대인의 정보 제시 의무 납세증명서",
        ),
        (
            r"(?:기간|계약).{0,16}(?:끝|만료)",
            r"보증금.{0,35}(?:법원|신청|이사)|돈을?\s*못\s*(?:받|돌려받).{0,20}이사",
            "임차권등기명령 신청 보증금 반환",
        ),
        (
            r"(?:다가구|같은 건물|다른 세대|선순위)",
            r"보증금.{0,20}(?:얼마|액수|금액|합계|알아|확인|열람)",
            "확정일자 임대차 정보제공 보증금",
        ),
    ),
}


def _search_terms(query, source_type):
    # Match the original wording before adding topic vocabulary.
    expansions = [
        terms for first, second, terms in _QUERY_EXPANSIONS.get(source_type, ())
        if re.search(first, query) and re.search(second, query)
    ]
    return _tokens(" ".join([query, *expansions]))


def search_public_corpus(query, *, source_type, limit=5, root=KNOWLEDGE_BASE):
    """Rank one collection. Pass a public topic query, never document text."""
    if source_type not in COLLECTIONS:
        raise ValueError(f"unknown source type: {source_type}")
    terms = _search_terms(query, source_type)
    if limit <= 0 or not terms:
        return []
    title_index, text_index = _indexes(Path(root).resolve(), source_type)
    title_scores = title_index.score(terms)
    text_scores = text_index.score(terms)
    ranked = sorted(
        ((title_score * 2 + text_score, record)
         for record, title_score, text_score in zip(title_index.records, title_scores, text_scores)),
        key=lambda item: (-item[0], item[1].id),
    )
    return [record for score, record in ranked if score > 0][:limit]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_type", choices=COLLECTIONS)
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    results = search_public_corpus(args.query, source_type=args.source_type, limit=args.limit)
    output = [{"id": item.id, "title": item.title, "url": item.url} for item in results]
    sys.stdout.buffer.write((json.dumps(output, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
