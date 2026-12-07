"""분석 시간 측정: 시연 시나리오를 POST /analyses로 돌려 단계별 시간을 잽니다.

팀 코드는 고치지 않습니다. 시연 서버와 같은 엔진(get_analysis_engine: 검색 모드·Gemini 타임아웃은 .env 그대로)을 만든 뒤,
단계 함수를 시간 재는 함수로 감싸 끼우고, 서버 앱을 같은 프로세스에서 띄워(TestClient) 요청부터 응답까지 잽니다.

- 캐시 있음: data/local/public_api_cache.sqlite를 실행마다 임시 폴더에 새로 복사해 PUBLIC_API_CACHE_PATH로 씀 (원본은 읽기만)
- 캐시 없음: PUBLIC_API_CACHE=off
- 분석 저장 DB와 로그인 계정은 임시 폴더에 새로 만듦 (시연 DB를 건드리지 않음)
- Gemini: 요청 수, 응답 수신 수(HTTP 응답을 받아 글자가 나옴), 최종 반영 수(검증을 통과해 카드·특약 안내가 바뀜)를 따로 셈

사용 (backend 폴더에서):
    .venv\\Scripts\\python.exe ..\\scripts\\measure_timing.py --pdf-dir <demo_scenarios\\pdf> --repeat 3 --out <결과 폴더>
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from functools import partial, wraps
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
CACHE_SOURCE = REPO_ROOT / "data" / "local" / "public_api_cache.sqlite"

ADDR_601 = "서울특별시 노원구 노해로 508 상계주공6단지아파트 601동 1003호"
ADDR_626 = "서울특별시 노원구 노해로 508 상계주공6단지아파트 626동 1003호"
ADDR_TRUST = "서울 노원구 노해로 508 상계주공6단지 626동 1003호"

# (번호, 이름, 주소, 보증금, 면적, 등기부 파일, 계약서 파일들)  1~6은 README_시나리오.md 기준
# 7·8은 가상 계약서(samples/fake_contract_jeonse.pdf, 사진 2장)를 넣은 전체 흐름. 등기부는 시나리오 6 신탁 PDF
CONTRACT_PHOTOS = ["photo_p1_page1.jpg", "photo_p2_special_terms.jpg"]
SCENARIOS = [
    (1, "안전", ADDR_601, 300_000_000, 58.01, "가상등기부_안전.pdf", []),
    (2, "주의", ADDR_601, 360_000_000, 58.01, "가상등기부_주의.pdf", []),
    (3, "위험", ADDR_601, 420_000_000, 58.01, "가상등기부_위험.pdf", []),
    (4, "판단보류(스캔본)", ADDR_601, 360_000_000, 58.01, "가상등기부_판단보류_스캔본.pdf", []),
    (5, "면적 자동", ADDR_626, 300_000_000, None, None, []),
    (6, "신탁등기", ADDR_TRUST, 100_000_000, 58.01, "가상등기부_신탁등기.pdf", []),
    (7, "계약서 PDF", ADDR_TRUST, 630_000_000, 58.01, "가상등기부_신탁등기.pdf", ["fake_contract_jeonse.pdf"]),
    (8, "계약서 사진 2장", ADDR_TRUST, 630_000_000, 58.01, "가상등기부_신탁등기.pdf", CONTRACT_PHOTOS),
]

STAGES = [
    ("address", "주소"),
    ("registry", "등기부 읽기(OCR 포함)"),
    ("unit_area", "면적 자동(건축물대장)"),
    ("price", "시세(공공 API)"),
    ("contract", "계약서 특약"),
    ("grade", "등급"),
    ("report", "근거 카드 단계 전체"),
    ("retrieve", "공개 근거 검색(RAG)"),
    ("gemini", "Gemini 호출"),
]


class Recorder:
    def __init__(self):
        self.reset()

    def reset(self):
        self.seconds = defaultdict(float)
        self.calls = defaultdict(int)
        self.gemini_received = 0
        self.gemini_applied = 0
        self.drafts = 0
        self.cache_events = defaultdict(int)  # api / cache / stale_cache
        self.api_namespaces = set()

    def timed(self, key, func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            try:
                return func(*args, **kwargs)
            finally:
                self.seconds[key] += time.perf_counter() - start
                self.calls[key] += 1
        return wrapper


REC = Recorder()


def build_engine():
    """시연 서버와 같은 엔진을 만들고 단계 함수를 감쌉니다."""
    import ai.report_cards as report_cards
    from app.api.deps import get_analysis_engine
    from app.core.config import get_settings

    settings = get_settings()
    engine = get_analysis_engine()
    for field, key in [("resolve_address", "address"), ("analyze_registry", "registry"),
                       ("find_unit_area", "unit_area"), ("analyze_price", "price"),
                       ("analyze_contract", "contract"), ("build_analysis_result", "grade")]:
        setattr(engine, field, REC.timed(key, getattr(engine, field)))

    kw = dict(engine.enrich_report.keywords)
    compose = kw.get("compose")
    if compose is not None:  # Gemini HTTP 요청 자체를 감쌈. None이면 응답을 못 받음(타임아웃·오류·중단)
        selector = compose.__self__
        request = REC.timed("gemini", selector._request)

        def counted_request(*args, **kwargs):
            text = request(*args, **kwargs)
            if text is not None:
                REC.gemini_received += 1
            return text
        selector._request = counted_request
    kw["retrieve"] = REC.timed("retrieve", kw["retrieve"])
    engine.enrich_report = REC.timed("report", partial(engine.enrich_report.func, **kw))

    original_apply = report_cards.apply_grounded_draft

    def counted_apply(item, **kwargs):  # 검증을 통과해 반영되면 새 항목을, 아니면 받은 항목을 그대로 돌려줌
        out = original_apply(item, **kwargs)
        if kwargs.get("compose") is not None and item.get("evidence"):
            REC.drafts += 1
            if out is not item:
                REC.gemini_applied += 1
        return out
    report_cards.apply_grounded_draft = counted_apply

    import document.api_cache.store as cache_store
    original_record = cache_store._record

    def counted_record(event):  # 공공 API 응답을 캐시에서 꺼냈는지, 실제로 불렀는지 하나씩 셈
        REC.cache_events[event.source] += 1
        if event.source != "cache":
            REC.api_namespaces.add(event.namespace)
        original_record(event)
    cache_store._record = counted_record

    engine_run = engine.run
    engine.run = REC.timed("engine", engine_run)
    return engine, settings


def gemini_state(rec: Recorder, gemini_configured: bool) -> str:
    requests = rec.calls["gemini"]
    if not gemini_configured:
        return "설정 없음"
    if requests == 0:
        return "호출 없음"
    if rec.gemini_received == 0:
        return "실패해서 기본 안내"
    if rec.gemini_applied == rec.drafts and rec.drafts > 0:
        return "정상 응답·반영"
    if rec.gemini_applied == 0:
        return "응답 받았지만 반영 안 됨(기본 안내)"
    return "일부만 반영"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf-dir", required=True, type=Path)
    parser.add_argument("--contract-dir", type=Path, help="계약서 파일 폴더 (시나리오 7·8)")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "scripts" / "timing_out")
    parser.add_argument("--only", type=int, nargs="*", help="시나리오 번호만 (시험용)")
    parser.add_argument("--modes", nargs="*", default=["cache", "nocache"])
    args = parser.parse_args()

    work = Path(tempfile.mkdtemp(prefix="timing_"))
    os.environ["DATABASE_PATH"] = str(work / "analyses.db")
    os.environ.pop("PUBLIC_API_CACHE", None)
    sys.path[:0] = [str(BACKEND_DIR), str(REPO_ROOT)]

    from fastapi.testclient import TestClient
    from app.api.deps import get_analysis_engine
    from app.main import create_app

    engine, settings = build_engine()
    gemini_configured = engine.enrich_report.__wrapped__.keywords.get("compose") is not None
    app = create_app()
    app.dependency_overrides[get_analysis_engine] = lambda: engine
    client = TestClient(app)
    token = client.post("/api/auth/signup", json={"username": "timing_user", "password": "timing-pass-1"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    scenarios = [s for s in SCENARIOS if not args.only or s[0] in args.only]

    def run_once(scenario, mode, round_no):
        no, name, address, deposit, area, pdf, contracts = scenario
        if mode == "cache":
            path = work / f"cache_{no}_{round_no}.sqlite"
            shutil.copyfile(CACHE_SOURCE, path)
            os.environ.pop("PUBLIC_API_CACHE", None)
            os.environ["PUBLIC_API_CACHE_PATH"] = str(path)
        else:
            os.environ["PUBLIC_API_CACHE"] = "off"
            os.environ.pop("PUBLIC_API_CACHE_PATH", None)
        form = {"address": address, "property_type": "아파트", "deposit": str(deposit)}
        if area is not None:
            form["area_m2"] = str(area)
        files = [("registry_file", (pdf, (args.pdf_dir / pdf).read_bytes(), "application/pdf"))] if pdf else []
        for name_ in contracts:
            kind = "application/pdf" if name_.endswith(".pdf") else "image/jpeg"
            files.append(("contract_files", (name_, (args.contract_dir / name_).read_bytes(), kind)))
        files = files or None
        REC.reset()
        start = time.perf_counter()
        response = client.post("/api/analyses", data=form, files=files, headers=headers)
        total = time.perf_counter() - start
        body = response.json()
        result = body.get("result") or {}
        events = REC.cache_events
        sources = f"캐시 {events['cache']} / API {events['api']}" + (f" / 오래된 캐시 {events['stale_cache']}" if events["stale_cache"] else "")
        if REC.api_namespaces:
            sources += f" ({', '.join(sorted(REC.api_namespaces))})"
        row = {
            "시나리오": no, "이름": name, "캐시": "있음" if mode == "cache" else "없음", "회차": round_no,
            "HTTP": response.status_code, "등급": result.get("grade"),
            "공공데이터 출처": sources,
            "전체(s)": round(total, 3),
        }
        for key, label in STAGES:
            row[f"{label}(s)"] = round(REC.seconds[key], 3) if REC.calls[key] else ""
        row["업로드·저장·응답(s)"] = round(total - REC.seconds["engine"], 3)
        terms = result.get("special_terms") or {}
        row["특약 상태"] = terms.get("extraction_status") or "-"
        row["특약 개수(기본+직접 쓴)"] = (f"{len(terms.get('base_terms') or [])}+{len(terms.get('custom_terms') or [])}"
                                       if terms else "")
        row["검색 횟수"] = REC.calls["retrieve"]
        row["Gemini 요청"] = REC.calls["gemini"]
        row["Gemini 응답 수신"] = REC.gemini_received
        row["Gemini 반영 대상"] = REC.drafts
        row["Gemini 최종 반영"] = REC.gemini_applied
        row["Gemini 상태"] = gemini_state(REC, gemini_configured)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        return row

    print(f"검색 모드={settings.rag_search_mode}, Gemini 타임아웃={settings.gemini_timeout}s, "
          f"Gemini 설정={'있음' if gemini_configured else '없음'}", flush=True)
    run_once(scenarios[0], args.modes[0], 0)  # 준비 실행(모듈·OCR·검색 색인 불러오기). 기록하지 않음. 고른 캐시 방식 그대로
    rows = []
    for round_no in range(1, args.repeat + 1):
        for mode in args.modes:
            for scenario in scenarios:
                rows.append(run_once(scenario, mode, round_no))

    args.out.mkdir(parents=True, exist_ok=True)
    with open(args.out / "timing_runs.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (args.out / "timing_summary.md").write_text(summary(rows, settings), encoding="utf-8")
    client.close()
    shutil.rmtree(work, ignore_errors=True)
    print(f"저장: {args.out}")


def _ok(row) -> bool:
    """성공한 분석(HTTP 2xx)만 시간·목표 달성 집계에 넣습니다. CSV에서 읽으면 HTTP가 문자열이라 str로 봅니다."""
    return str(row["HTTP"]).startswith("2")


def summary(rows, settings):
    groups = defaultdict(list)
    for r in rows:
        groups[(r["시나리오"], r["이름"], r["캐시"])].append(r)

    def med(values):
        nums = [v for v in values if v != ""]
        return f"{statistics.median(nums):.2f}" if nums else "-"

    stage_cols = [f"{label}(s)" for _, label in STAGES]
    lines = [
        "# 분석 시간 측정 결과",
        "",
        f"- 검색 모드 {settings.rag_search_mode}, Gemini 타임아웃 {settings.gemini_timeout}초(시연 서버 설정)",
        "- 전체 = POST /api/analyses 요청부터 응답까지. 값은 3회 중앙값(초), 최대는 3회 중 가장 느린 값",
        "- 개발 PC(정현 노트북, Windows) 한 대에서 잰 값. 시연 서버·다른 PC에서는 달라질 수 있음",
        "- 빈칸(-)은 그 단계가 불리지 않은 경우",
        "- 시간과 60초 판정은 성공한 분석(HTTP 2xx)만으로 계산. 실패한 분석은 '성공/실패' 칸에만 셈",
        "",
        "| 시나리오 | 캐시 | 성공/실패 | 전체 중앙값 | 전체 최대 | 60초 이내 | " + " | ".join(c.removesuffix("(s)") for c in stage_cols)
        + " | 검색 횟수 | Gemini 요청/수신/반영 | Gemini 상태 | 공공데이터 출처 |",
        "|" + "---|" * (10 + len(stage_cols)),
    ]
    for (no, name, cache), group in sorted(groups.items()):
        rs = [r for r in group if _ok(r)]
        counts = f"{len(rs)}/{len(group) - len(rs)}"
        if not rs:  # 성공이 없으면 시간도 목표 달성도 판단할 수 없음
            lines.append(f"| {no}. {name} | {cache} | {counts} | - | - | 판단 불가 | "
                         + " | ".join("-" for _ in stage_cols) + " | - | - | - | - |")
            continue
        totals = [r["전체(s)"] for r in rs]
        states = sorted({r["Gemini 상태"] for r in rs})
        g = rs[-1]
        lines.append(
            f"| {no}. {name} | {cache} | {counts} | {statistics.median(totals):.2f} | {max(totals):.2f} | "
            f"{'예' if max(totals) <= 60 else '아니오'} | "
            + " | ".join(med([r[c] for r in rs]) for c in stage_cols)
            + f" | {g['검색 횟수']} | {g['Gemini 요청']}/{g['Gemini 응답 수신']}/{g['Gemini 최종 반영']}"
            f" | {', '.join(states)} | {', '.join(sorted({r['공공데이터 출처'] for r in rs}))} |"
        )
    ok_rows = [r for r in rows if _ok(r)]
    failed = len(rows) - len(ok_rows)
    lines.append("")
    if ok_rows:
        worst = max(r["전체(s)"] for r in ok_rows)
        lines.append(f"전체 {len(rows)}회 중 성공 {len(ok_rows)}회, 실패 {failed}회. 성공한 분석 중 가장 느린 것: {worst:.2f}초 (목표 60초)")
    else:
        lines.append(f"전체 {len(rows)}회 모두 실패해 60초 목표 달성 여부를 판단할 수 없음")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
