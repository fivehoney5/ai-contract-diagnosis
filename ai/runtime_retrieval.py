"""Retrieve approved report evidence via the server's public search backend."""
import logging
from functools import lru_cache
from threading import Lock

from .corpus_search import COLLECTIONS, search_public_corpus
from .hybrid_search import HybridSearch, MODEL, RERANKER
from .public_evidence import DEPOSIT_RETURN_EVIDENCE, OTHER_TENANT_EVIDENCE
from .report_retrieval import LEASE_RIGHT_SOURCES

logger = logging.getLogger(__name__)
TOPICS = {
    "lease": (*LEASE_RIGHT_SOURCES, (
        "precedent", "2024다326398 임차권등기 대항력 점유 상실", {
            "prec:605771": (
                "임차권등기를 마치기 전에 이사해 기존 대항력을 잃은 사건이에요. "
                "대법원은 나중에 등기를 마쳐도 이전 대항력이 소급해 되살아나지는 않는다고 판단했어요. "
                "이전 세입자의 권리 순서를 확인할 때는 임차권등기가 완료된 시점과 다른 권리의 설정 시점을 함께 살펴보세요."
            ),
        },
    )),
    "registry_recheck": (("incident", "잔금 지급 직전 등기부 재확인 당일 임대인 변경 주택담보대출", {
        "incident:hug:same-day-owner-change": None,
    }),),
    "ownership_restriction": (("qna", "임대인 국세 체납 주택 압류 보증금 반환", {
        "qna:6443": "임대인의 국세 체납으로 임차주택이 압류된 상황을 다룬 생활법령 문답입니다.",
    }),),
    "jeonse_ratio": (("incident", "깡통전세 전세가율 주택 시세 보증금 반환", {
        "incident:hug:underwater-lease": None,
    }),),
    "senior_burden": (("incident", "선순위 임차보증금 근저당 허위 고지", {
        "incident:hug:senior-claims": None,
    }),),
    "other_tenants": (("law", "확정일자 부여현황 다른 세대 보증금 임대차 정보제공", OTHER_TENANT_EVIDENCE),),
    "return_delay": (
        ("qna", "새로운 세입자가 들어오면 보증금을 돌려준다고 합니다 보증금 반환", DEPOSIT_RETURN_EVIDENCE),
        ("template", "표준계약서 제9조 계약 종료 동시 보증금 반환", {
            "template:moj:lease-2023-article-9": None,
        }),
    ),
    "trust": (("incident", "신탁회사 동의 없는 계약 임대 권한", {
        "incident:hug:trust-consent": None,
        "incident:hug:unfulfilled-release": None,
    }),),
    "security_interest": (
        ("template", "표준계약서 전입신고 다음 날 담보권 설정 제한", {"template:moj:lease-2023-1": None}),
        ("case", "전입신고 대항력 다음 날 0시", {"case:sc:99da9981": None}),
    ),
}


def make_retriever(mode="bm25"):
    index_lock = Lock()

    @lru_cache(maxsize=1)
    def models():
        from sentence_transformers import CrossEncoder, SentenceTransformer

        encoder = SentenceTransformer(MODEL, local_files_only=True)
        reranker = CrossEncoder(RERANKER, local_files_only=True) if mode == "rerank" else None
        return encoder.encode, reranker.predict if reranker else None

    @lru_cache(maxsize=len(COLLECTIONS))
    def index(source_type):
        try:
            encode, rerank = models()
            return HybridSearch(encode, source_type=source_type), rerank
        except (ImportError, OSError, RuntimeError, ValueError):
            logger.warning("Local hybrid retrieval unavailable for %s; using BM25", source_type)
            return None, None

    def retrieve(query, *, source_type, limit):
        if mode in {"hybrid", "rerank"}:
            with index_lock:
                search, rerank = index(source_type)
            if search is not None:
                try:
                    return search.search(query, limit=limit, rerank=rerank)
                except (OSError, RuntimeError, ValueError):
                    logger.warning("Hybrid query failed for %s; using BM25", source_type)
        return search_public_corpus(query, source_type=source_type, limit=limit)

    return retrieve


def evidence_for(topic, retrieve):
    citations = []
    for kind, query, approved in TOPICS[topic]:
        try:
            records = retrieve(query, source_type=kind, limit=5)
        except (OSError, ValueError):
            logger.warning("Public corpus unavailable for %s", kind)
            continue
        for record in records:
            if record.source_type == kind and record.id in approved:
                citations.append({
                    "id": record.id, "title": record.title, "url": record.url,
                    "summary": approved[record.id] or record.text, "text_type": "paraphrase",
                })
    return citations
