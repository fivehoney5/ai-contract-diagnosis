"""국가법령정보 API로 주택임대차·전세 관련 대법원 판례를 모아 data/knowledge_base/precedents/에 JSONL로 저장합니다.

실행 (backend 폴더에서):
    python -m app.collectors.precedents

한 줄 = 판례 하나. 판시사항·판결요지·참조조문·참조판례만 저장하고 판례 전문(판례내용)은 저장하지 않습니다
(길고, 리포트 근거로는 판결요지면 충분). 원문은 url의 국가법령정보센터 페이지에서 봅니다.

고르는 방법
1. 주제마다 대법원(org=400201) 판례를 본문 검색(search=2)으로 최대 100건 받습니다. 결과는 선고일 최신순입니다.
2. 응답의 법원명도 한 번 더 확인해 대법원 판결만 남깁니다.
3. 상세를 받아 판시사항·판결요지에 주택임대차·전세 관련 말이 있는 것만 남기고,
   상가건물 임대차만 다룬 판례는 뺍니다. 참조조문에만 관련 법이 있는 판례(예: 농지 임대차)는
   AI가 자동으로 인용하지 않도록 넣지 않습니다. 주제마다 최대 MAX_PER_TOPIC건.
API 응답의 상세 링크에는 OC(신청자 아이디)가 들어 있어서 저장하지 않고, 공개 주소를 따로 만듭니다.
"""

import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.clients.law import LawApiClient
from app.collectors.text import html_to_text
from app.core.config import get_settings

OUTPUT_DIR = Path(__file__).resolve().parents[3] / "data" / "knowledge_base" / "precedents"
OUTPUT_FILE = "supreme_court.jsonl"
MAX_PER_TOPIC = 8
MAX_DETAIL_PER_TOPIC = 30  # 주제마다 상세 조회 상한 (API 호출 수 제한)
SUPREME_COURT_ORG = "400201"  # 판례 목록 API의 법원종류 코드 (대법원)

# 이 말 중 하나가 판시사항·판결요지에 있어야 남깁니다 (참조조문만 일치하면 뺌)
HOUSING_TERMS = ("주택임대차보호법", "주택임대차", "임차주택", "전세권", "전세보증금", "전세사기")
COMMERCIAL_ONLY = "상가건물 임대차보호법"


@dataclass(frozen=True)
class Topic:
    name: str  # 기록에 남길 주제 이름
    query: str  # 본문 검색어


TOPICS: tuple[Topic, ...] = (
    Topic("대항력", "주택임대차보호법 대항력"),
    Topic("우선변제권·확정일자", "우선변제권 확정일자"),
    Topic("보증금 반환", "주택 임대차보증금 반환"),
    Topic("임차권등기명령", "임차권등기명령"),
    Topic("전세권·근저당 순위", "전세권 근저당권 순위"),
    Topic("소액임차인 최우선변제", "소액임차인 최우선변제"),
    Topic("전입신고와 근저당", "주택임대차 전입신고 근저당"),
    Topic("전세사기", "전세사기"),
)


def _as_list(value: Any) -> list:
    if value is None or value == "":
        return []
    return value if isinstance(value, list) else [value]


def _date(text: str | None) -> str | None:
    """'2026.02.26' 또는 '20260226' → '2026-02-26'."""
    digits = "".join(ch for ch in str(text or "") if ch.isdigit())
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}" if len(digits) == 8 else None


def supreme_court_items(search_result: dict) -> list[dict]:
    """검색 결과에서 대법원 판결만 (응답 순서 = 선고일 최신순)."""
    items = _as_list((search_result or {}).get("PrecSearch", {}).get("prec"))
    return [i for i in items if i.get("법원명") == "대법원" and i.get("판례일련번호")]


def public_url(case_no: str) -> str:
    return f"https://www.law.go.kr/판례/({quote(case_no)})"


def is_relevant(detail: dict) -> bool:
    """판시사항이나 판결요지에서 주택임대차·전세 관련성이 확인되는 판례만.

    참조조문은 보지 않습니다. 참조조문에만 주택임대차보호법이 있는 판례(예: 농지 임대차의 대항력)는
    리포트 근거로 자동 인용되면 오해를 줄 수 있어서입니다.
    """
    holdings = html_to_text(detail.get("판시사항"))
    summary = html_to_text(detail.get("판결요지"))
    text = " ".join((holdings, summary))
    if not any(term in text for term in HOUSING_TERMS):
        return False
    # 상가건물 임대차만 다룬 판례는 뺌 (주택 쪽 말이 함께 있으면 남김)
    return not (COMMERCIAL_ONLY in text and "주택" not in text.replace(COMMERCIAL_ONLY, ""))


def build_record(detail: dict, serial: str, topic: Topic, collected_at: str) -> dict:
    holdings = html_to_text(detail.get("판시사항"))
    summary = html_to_text(detail.get("판결요지"))
    case_no = (detail.get("사건번호") or "").strip()
    return {
        "id": f"prec:{serial}",
        "source_type": "precedent",
        "case_no": case_no,
        "case_name": (detail.get("사건명") or "").strip(),
        "court": detail.get("법원명"),
        "decision_date": _date(detail.get("선고일자")),
        "case_type": detail.get("사건종류명"),
        "judgment_type": detail.get("판결유형"),
        "holdings": holdings,  # 판시사항
        "summary": summary,  # 판결요지
        "text": "\n\n".join(t for t in (holdings, summary) if t),  # 검색용 (판시사항 + 판결요지)
        "ref_articles": html_to_text(detail.get("참조조문")),
        "ref_cases": html_to_text(detail.get("참조판례")),
        "topics": [topic.name],
        "url": public_url(case_no) if case_no else None,
        "collected_at": collected_at,
    }


async def collect(client: LawApiClient, topics: tuple[Topic, ...], output_dir: Path) -> dict[str, Any]:
    collected_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    records: dict[str, dict] = {}
    per_topic: dict[str, int] = {}
    for topic in topics:
        result = await client.search(topic.query, target="prec", display=100, search=2, org=SUPREME_COURT_ORG)
        kept = 0
        for item in supreme_court_items(result)[:MAX_DETAIL_PER_TOPIC]:
            if kept >= MAX_PER_TOPIC:
                break
            serial = str(item["판례일련번호"])
            if f"prec:{serial}" in records:  # 다른 주제에서 이미 받은 판례
                record = records[f"prec:{serial}"]
                if topic.name not in record["topics"]:
                    record["topics"].append(topic.name)
                kept += 1
                continue
            detail = (await client.detail(serial, target="prec") or {}).get("PrecService") or {}
            if not is_relevant(detail):
                continue
            records[f"prec:{serial}"] = build_record(detail, serial, topic, collected_at)
            kept += 1
        per_topic[topic.name] = kept
        print(f"{topic.name}: {kept}건")

    rows = sorted(records.values(), key=lambda r: r["decision_date"] or "", reverse=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / OUTPUT_FILE).open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    manifest = {
        "source": "국가법령정보 공동활용 Open API 판례 (target=prec, 본문 검색)",
        "collected_at": collected_at,
        "file": OUTPUT_FILE,
        "record_count": len(rows),
        "filters": {
            "court": f"대법원 (org={SUPREME_COURT_ORG})",
            "must_mention_any": list(HOUSING_TERMS),
            "checked_fields": ["판시사항", "판결요지"],
            "excluded": "상가건물 임대차만 다룬 판례",
            "max_per_topic": MAX_PER_TOPIC,
        },
        "topics": [{"name": t.name, "query": t.query, "kept": per_topic.get(t.name, 0)} for t in topics],
        "fields_not_stored": "판례내용(전문)",
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str]) -> int:
    client = LawApiClient(get_settings())
    if not client.configured:
        print("LAW_API_OC가 .env에 없습니다.", file=sys.stderr)
        return 1
    manifest = asyncio.run(collect(client, TOPICS, OUTPUT_DIR))
    print(f"판례 {manifest['record_count']}건 → {OUTPUT_DIR / OUTPUT_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
