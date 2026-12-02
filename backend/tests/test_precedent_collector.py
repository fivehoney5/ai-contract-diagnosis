"""판례 수집 테스트. 사건번호·내용은 모두 지어낸 값입니다."""

import asyncio
import json

import httpx

from app.clients.law import LawApiClient
from app.collectors import precedents
from app.collectors.precedents import Topic, build_record, collect, is_relevant, public_url, supreme_court_items
from app.core.config import Settings

HOUSING = {
    "사건번호": "2099다1001", "사건명": "보증금반환", "법원명": "대법원", "선고일자": "20991231",
    "사건종류명": "민사", "판결유형": "판결",
    "판시사항": "<br/> 주택임대차보호법상 대항력의 존속 요건<br/>",
    "판결요지": "<br/> 주택의 인도와 주민등록은 대항력을 유지하기 위해서도 계속 존속해야 한다.<br/>",
    "참조조문": "주택임대차보호법 제3조 제1항", "참조판례": "대법원 2099. 1. 1. 선고 2098다1 판결",
    "판례내용": "【원고】 김가상 …(긴 전문)…",
}
COMMERCIAL = {**HOUSING, "사건번호": "2099다1002", "판시사항": "상가건물 임대차보호법상 권리금 회수기회 보호",
              "판결요지": "임대인은 권리금 회수를 방해하면 안 된다.", "참조조문": "상가건물 임대차보호법 제10조의4"}
NO_SUMMARY = {**HOUSING, "사건번호": "2099다1003", "판시사항": "", "판결요지": ""}


def test_supreme_court_items_keep_only_supreme_court():
    result = {"PrecSearch": {"prec": [
        {"법원명": "대법원", "판례일련번호": "1"},
        {"법원명": "", "데이터출처명": "국세법령정보시스템", "판례일련번호": "2"},
        {"법원명": "서울고등법원", "판례일련번호": "3"},
    ]}}
    assert [i["판례일련번호"] for i in supreme_court_items(result)] == ["1"]
    assert supreme_court_items({"PrecSearch": {"prec": {"법원명": "대법원", "판례일련번호": "9"}}})[0]["판례일련번호"] == "9"
    assert supreme_court_items({}) == []


def test_relevance_filter():
    assert is_relevant(HOUSING)
    assert not is_relevant(COMMERCIAL)  # 상가건물 임대차만 다룸
    assert not is_relevant(NO_SUMMARY)  # 판시사항·판결요지 없음
    mixed = {**COMMERCIAL, "판결요지": "상가건물 임대차보호법과 주택임대차보호법의 대항력 요건은 같다."}
    assert is_relevant(mixed)  # 주택 쪽도 함께 다루면 남김
    # 참조조문에만 주택임대차보호법이 있는 판례(농지 임대차 등)는 자동 인용되지 않게 뺌 (은총님 #61 리뷰)
    farmland = {**HOUSING, "판시사항": "농지 임대차의 대항력 요건", "판결요지": "농지법상 임차인은 대항력을 갖는다.",
                "참조조문": "농지법 제24조, 주택임대차보호법 제3조"}
    assert not is_relevant(farmland)


def test_build_record_has_no_full_text():
    r = build_record(HOUSING, "777", Topic("대항력", "q"), "2026-12-02T00:00:00+09:00")
    assert r["id"] == "prec:777" and r["source_type"] == "precedent"
    assert r["decision_date"] == "2099-12-31"
    assert r["holdings"] == "주택임대차보호법상 대항력의 존속 요건"
    assert r["text"].startswith("주택임대차보호법상 대항력") and "계속 존속" in r["text"]
    assert r["url"] == public_url("2099다1001") and r["url"].startswith("https://www.law.go.kr/판례/(")
    assert "김가상" not in json.dumps(r, ensure_ascii=False)  # 판례 전문은 저장하지 않음
    assert r["topics"] == ["대항력"]


def test_collect_filters_dedupes_and_hides_oc(tmp_path, monkeypatch):
    monkeypatch.setattr(precedents, "MAX_PER_TOPIC", 2)
    details = {"11": HOUSING, "12": COMMERCIAL, "13": {**HOUSING, "사건번호": "2098다5", "선고일자": "20980101"}}
    seen_search_params = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("lawSearch.do"):
            seen_search_params.append(dict(request.url.params))
            link = "/DRF/lawService.do?OC=secret-id&target=prec&ID=11"
            return httpx.Response(200, json={"PrecSearch": {"prec": [
                {"법원명": "대법원", "판례일련번호": "11", "판례상세링크": link},
                {"법원명": "대법원", "판례일련번호": "12", "판례상세링크": link},
                {"법원명": "", "판례일련번호": "99"},
                {"법원명": "대법원", "판례일련번호": "13", "판례상세링크": link},
            ]}})
        return httpx.Response(200, json={"PrecService": details[request.url.params["ID"]]})

    client = LawApiClient(Settings(_env_file=None, law_api_oc="secret-id"), transport=httpx.MockTransport(handler))
    topics = (Topic("대항력", "주택임대차보호법 대항력"), Topic("보증금 반환", "보증금 반환"))
    manifest = asyncio.run(collect(client, topics, tmp_path))

    content = (tmp_path / "supreme_court.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in content.splitlines()]
    assert [r["id"] for r in rows] == ["prec:11", "prec:13"]  # 상가(12)·하급심(99) 제외, 최신순
    assert rows[0]["topics"] == ["대항력", "보증금 반환"]  # 두 주제에서 찾았으면 하나로 합침
    assert "secret-id" not in content and "secret-id" not in (tmp_path / "manifest.json").read_text(encoding="utf-8")
    assert manifest["record_count"] == 2 and [t["kept"] for t in manifest["topics"]] == [2, 2]
    # 본문 검색 + 대법원만 요청 (하급심이 많아 대법원 판례가 100건 밖으로 밀리지 않게)
    assert all(p["search"] == "2" and p["target"] == "prec" and p["org"] == "400201" for p in seen_search_params)
