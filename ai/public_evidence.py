"""Resolve reviewed citation IDs against the collected public knowledge base."""
import json
from functools import lru_cache
from pathlib import Path

KNOWLEDGE_BASE = Path(__file__).resolve().parents[1] / "data" / "knowledge_base"

OTHER_TENANT_EVIDENCE = {
    "law:001248:제3조의6": "확정일자 부여일, 차임과 보증금 등 정보를 요청할 수 있습니다. 계약 예정자는 임대인 동의가 필요합니다.",
    "law:004950:제6조": "계약 예정자가 요청할 수 있는 정보에는 임대차 목적물, 확정일자 부여일, 차임·보증금, 임대차기간이 포함됩니다.",
}
DEPOSIT_RETURN_EVIDENCE = {
    "qna:2464": "새 임차인이 들어올 때 보증금을 돌려주겠다는 상황에서, 반환 전에 이사하면 권리 유지에 영향을 줄 수 있다고 안내합니다.",
    "qna:2478": "임대차 종료 후 임차주택을 넘겨주는 의무와 보증금을 돌려주는 의무는 동시에 이행한다고 안내합니다.",
}


@lru_cache(maxsize=1)
def _load_records():
    records = {}
    for folder in ("laws", "qna", "templates", "incidents", "guides"):
        for path in sorted((KNOWLEDGE_BASE / folder).glob("*.jsonl")):
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeError):
                continue
            for line in lines:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and isinstance(record.get("id"), str):
                    records[record["id"]] = record
    return records


def resolve_evidence(summaries):
    """Return reviewed summaries with the titles and URLs of available records."""
    records = _load_records()
    evidence = []
    for record_id, summary in summaries.items():
        record = records.get(record_id)
        if not record:
            continue
        url = record.get("url")
        if record.get("source_type") == "law" and record.get("law_name") and record.get("article"):
            title = f"{record['law_name']} {record['article']}"
        elif record.get("source_type") == "qna" and record.get("question"):
            title = record["question"]
        elif record.get("title") and (
            record.get("source_type") in ("template", "incident", "guide")
            or record_id == "guide:hug:trust-consent"
        ):
            title = record["title"]
        else:
            continue
        if isinstance(url, str) and url.startswith("https://"):
            evidence.append({
                "id": record_id, "title": title, "url": url,
                "summary": summary, "text_type": "paraphrase",
            })
    return evidence
