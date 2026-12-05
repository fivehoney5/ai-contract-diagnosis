"""Generate a paired Gemini vs. RAG evaluation using only public questions."""
import argparse
import json
import math
import sys
from pathlib import Path

import httpx

from app.clients.gemini import API_ROOT, GeminiEvidenceSelector

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "ai" / "eval" / "retrieval_cases.json"
DEFAULT_EVAL_TIMEOUT = 30.0
PROMPT_VERSION = 2


def _positive_timeout(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("Timeout must be a finite number of seconds greater than zero")
    return seconds


def compare_answers(cases, *, retrieve, generate, limit=3):
    """Return answer pairs and source checks. Answer quality is assessed separately."""
    rows = []
    for case in cases:
        references = retrieve(case["query"], source_type=case["source_type"], limit=limit)
        public = [{"id": item.id, "title": item.title, "text": item.text} for item in references]
        retrieved = [item["id"] for item in public]
        expected = set(case["expected_ids"])
        row = {
            "id": case["id"], "question": case["query"],
            "expected_ids": case["expected_ids"], "retrieved_ids": retrieved,
        }
        for name, context in (("llm_only", []), ("rag", public)):
            try:
                answer = generate(case["query"], context)
                text, citations = answer["answer"], answer["citations"]
                if not isinstance(text, str) or not text.strip() or not isinstance(citations, list):
                    raise ValueError("invalid answer")
                if not all(isinstance(item, str) for item in citations):
                    raise ValueError("invalid citations")
            except (httpx.HTTPError, ValueError, LookupError, TypeError):
                row[name] = {"status": "failed"}
                continue
            cited = list(dict.fromkeys(citations))
            row[name] = {
                "status": "ok", "answer": text, "cited_ids": cited,
                "expected_cited_ids": [item for item in cited if item in expected],
            }
            if name == "rag":
                row[name]["out_of_context_ids"] = [item for item in cited if item not in retrieved]
        rows.append(row)
    return rows


def make_generator(key, model, timeout, client):
    # Validate the model identifier before constructing an external URL.
    GeminiEvidenceSelector(key, model, timeout)
    url = f"{API_ROOT}/{model}:generateContent"

    def generate(question, references):
        prompt = {
            "instruction": (
                "공개 임대차 질문의 핵심에 먼저 답하고 쉬운 한국어로 설명하세요. "
                "결론을 바꾸는 조건이나 예외는 짧게 답하더라도 포함하세요. "
                "신청과 절차 완료의 효력을 구분하고, 일반 순위와 예외적으로 먼저 지급받는 범위를 구분하세요. "
                "질문에 없는 사실이나 조건의 충족 여부는 추정하지 마세요. "
                "공개 자료가 있으면 자료에 근거한 내용과 해당 ID만 인용하고, 부족한 사실은 확인이 필요하다고 알려 주세요. "
                "자료가 비어 있으면 아는 범위에서 답하되 출처 ID를 지어내지 마세요."
            ),
            "question": question, "public_evidence": references,
        }
        response = client.post(url, headers={"x-goog-api-key": key}, timeout=timeout, json={
            "contents": [{"parts": [{"text": json.dumps(prompt, ensure_ascii=False)}]}],
            "generationConfig": {
                "temperature": 0, "maxOutputTokens": 1024, "responseMimeType": "application/json",
                "responseJsonSchema": {
                    "type": "object", "required": ["answer", "citations"],
                    "properties": {
                        "answer": {"type": "string"},
                        "citations": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
        })
        response.raise_for_status()
        candidate = response.json()["candidates"][0]
        if candidate["finishReason"] != "STOP":
            raise ValueError("generation incomplete")
        parts = candidate["content"]["parts"]
        return json.loads("".join(part.get("text", "") for part in parts if not part.get("thought")))

    return generate


def make_retrieval(method):
    from functools import lru_cache

    from ai.corpus_search import search_public_corpus

    if method == "bm25":
        return search_public_corpus

    from sentence_transformers import CrossEncoder, SentenceTransformer
    from ai.hybrid_search import HybridSearch, MODEL, RERANKER

    encoder = SentenceTransformer(MODEL, local_files_only=True)
    rerank = CrossEncoder(RERANKER, local_files_only=True).predict if method == "rerank" else None

    @lru_cache(maxsize=None)
    def index(source_type):
        return HybridSearch(encoder.encode, source_type=source_type)

    def retrieve(query, *, source_type, limit):
        return index(source_type).search(query, limit=limit, rerank=rerank)

    return retrieve


def main():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from ai.evaluate_retrieval import measure

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retrieval", choices=("bm25", "hybrid", "rerank"), default="bm25")
    parser.add_argument("--retrieval-only", action="store_true", help="Score sources without calling Gemini")
    parser.add_argument("--cases", type=Path, default=CASES, help="Load labeled questions from this JSON file")
    parser.add_argument("--case", help="Run just one labeled case by ID")
    parser.add_argument("--model", help="Override GEMINI_MODEL for this run")
    parser.add_argument("--timeout", type=_positive_timeout, default=DEFAULT_EVAL_TIMEOUT,
                        help="Gemini timeout in seconds for this evaluation (default: %(default)s)")
    parser.add_argument("--out", type=Path, help="Also save the JSON report to this file")
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if args.case:
        cases = [case for case in cases if case["id"] == args.case]
    if not cases:
        parser.error("No labeled case matched")
    try:
        retrieve = make_retrieval(args.retrieval)
    except (ImportError, OSError, RuntimeError, ValueError):
        parser.error("Prepare the local BGE models before running hybrid or rerank evaluation")

    if args.retrieval_only:
        def ranked_ids(source_type, query, limit):
            return [item.id for item in retrieve(query, source_type=source_type, limit=limit)]

        result = {"retrieval": args.retrieval, **measure(cases, ranked_ids, limit=3)}
        exit_status = 0
    else:
        from app.core.config import get_settings

        settings = get_settings()
        key = (settings.gemini_api_key.get_secret_value() or settings.llm_api_key.get_secret_value()).strip()
        model = (args.model or settings.gemini_model).strip()
        if not (key and model):
            parser.error("Configure a Gemini key and model before running the live evaluation")
        with httpx.Client() as client:
            try:
                generate = make_generator(key, model, args.timeout, client)
            except ValueError as exc:
                parser.error(str(exc))
            rows = compare_answers(cases, retrieve=retrieve, generate=generate)
        result = {
            "model": model, "retrieval": args.retrieval, "timeout_seconds": args.timeout,
            "prompt_version": PROMPT_VERSION, "case_count": len(rows), "results": rows,
        }
        exit_status = int(any(row[name]["status"] != "ok" for row in rows for name in ("llm_only", "rag")))
    report = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out is not None:
        args.out.write_text(report, encoding="utf-8")
    sys.stdout.buffer.write(report.encode("utf-8"))
    return exit_status


if __name__ == "__main__":
    raise SystemExit(main())
