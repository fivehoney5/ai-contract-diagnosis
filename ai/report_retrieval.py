"""Turn reviewed public search hits into report citations."""
import logging
from functools import lru_cache

from .corpus_search import search_public_corpus

logger = logging.getLogger(__name__)

LEASE_RIGHT_SOURCES = (
    ("law", "임차권등기명령 보증금 반환", {
        "law:001248:제3조의3": "임대차가 끝난 뒤에도 보증금이 반환되지 않으면 임차인이 임차권등기명령을 신청할 수 있다고 규정합니다.",
    }),
    ("qna", "임차권등기명령 보증금 반환 이사 대항력 우선변제권", {
        "qna:5313": "이미 취득한 대항력과 우선변제권은 임차권등기명령에 따른 등기를 마친 뒤 이사해도 유지된다고 안내합니다.",
    }),
)


@lru_cache(maxsize=1)
def _retrieve_lease_right_sources():
    evidence = []
    for source_type, query, summaries in LEASE_RIGHT_SOURCES:
        try:
            records = search_public_corpus(query, source_type=source_type, limit=3)
        except (OSError, ValueError):
            logger.warning("Could not search the public %s collection for lease-right evidence", source_type)
            continue
        for record in records:
            if record.id in summaries:
                evidence.append({
                    "id": record.id,
                    "title": record.title,
                    "url": record.url,
                    "summary": summaries[record.id],
                    "text_type": "paraphrase",
                })
    return tuple(evidence)


def lease_right_citations():
    return [item.copy() for item in _retrieve_lease_right_sources()]
