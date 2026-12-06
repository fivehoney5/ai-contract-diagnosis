"""등기부 재확인 비교 테스트. 모두 지어낸 값입니다."""

import sqlite3
from dataclasses import replace

import pytest

from app.api.deps import get_analysis_engine, get_analysis_store
from app.main import app
from app.services.analysis_store import AnalysisStore
from app.services.recheck_compare import compare_results
from tests.conftest import logged_in_client
from tests.test_analyses import Calls, fake_engine


def result(grade, *, senior=148_000_000, counts=None, flags=(), registry="ok", ratio=0.75, transfers=1,
           last_owner="2017-05-10"):
    return {
        "grade": grade,
        "data_status": {"items": [{"part": "price", "status": "ok"}, {"part": "registry", "status": registry}]},
        "price_card": {"senior_burden_ratio": ratio},
        "registry_summary": None if registry != "ok" else {
            "senior_amount_total": senior,
            "senior_counts": counts or {"mortgage": 1, "hypothec": 0, "jeonse_right": 1, "lease_right": 0},
            "ownership_transfer_count": transfers,
            "last_ownership_date": last_owner,
        },
        "flags": [{"code": f[0], "level": f[1], "value": f[2] if len(f) > 2 else None} for f in flags],
    }


BEFORE = result("주의", flags=[("JEONSE_RIGHT_EXISTS", "주의"), ("REGISTRY_OUTDATED", "주의")])


def test_new_mortgage_and_seizure_raise_alert():
    after = result("위험", senior=268_000_000, ratio=1.05,
                   counts={"mortgage": 2, "hypothec": 0, "jeonse_right": 1, "lease_right": 0},
                   flags=[("OWNERSHIP_RESTRICTED", "위험"), ("JEONSE_RIGHT_EXISTS", "주의")])
    c = compare_results(BEFORE, after)
    assert c["status"] == "compared" and c["changed"] is True and c["alert"] is True
    assert c["grade"] == {"before": "주의", "after": "위험"}
    assert c["senior_amount_total"] == {"before": 148_000_000, "after": 268_000_000}
    assert c["senior_counts_changed"] == {"mortgage": {"before": 1, "after": 2}}
    assert [f["code"] for f in c["flags_added"]] == ["OWNERSHIP_RESTRICTED"]
    assert [f["code"] for f in c["flags_removed"]] == ["REGISTRY_OUTDATED"]  # 새로 뗀 등기부라 사라짐
    assert c["summary"][:3] == ["등급: 주의 → 위험", "선순위 합계: 148,000,000원 → 268,000,000원", "근저당: 1건 → 2건"]
    assert "새 신호: 압류·가압류·가처분·경매개시결정 (위험)" in c["summary"]
    assert any("을구에서 권리의 접수일과 금액" in line for line in c["summary"])
    assert any("갑구에서 어떤 등기가 추가됐는지" in line for line in c["summary"])


def test_no_change_and_only_outdated_flag_gone():
    same = compare_results(BEFORE, BEFORE)
    assert same["changed"] is False and same["alert"] is False
    assert same["summary"] == ["처음 분석과 비교해 등급·선순위·위험 신호가 바뀌지 않았어요."]

    fresh = compare_results(BEFORE, result("주의", flags=[("JEONSE_RIGHT_EXISTS", "주의")]))
    assert fresh["changed"] is True and fresh["alert"] is False  # 발급일 신호만 사라짐: 경고 아님
    assert fresh["summary"] == ["사라진 신호: 등기부 발급일이 오래됨"]


def test_cancelled_mortgage_is_change_without_alert():
    after = result("안전", senior=100_000_000, counts={"mortgage": 0, "hypothec": 0, "jeonse_right": 1, "lease_right": 0},
                   flags=[("JEONSE_RIGHT_EXISTS", "주의")])
    c = compare_results(BEFORE, after)
    assert c["changed"] is True and c["alert"] is False
    assert c["senior_counts_changed"] == {"mortgage": {"before": 1, "after": 0}}


def test_same_flag_with_more_count_raises_alert():
    # 가압류가 이미 1건 있던 집에 1건이 더 생김: 신호 코드는 같아도 건수가 늘면 경고 (준석님 리뷰)
    before = result("위험", flags=[("OWNERSHIP_RESTRICTED", "위험", 1)])
    after = result("위험", flags=[("OWNERSHIP_RESTRICTED", "위험", 2)])
    c = compare_results(before, after)
    assert c["changed"] is True and c["alert"] is True and c["flags_added"] == []
    assert c["flags_increased"] == [{"code": "OWNERSHIP_RESTRICTED", "level": "위험",
                                     "title": "압류·가압류·가처분·경매개시결정", "before": 1, "after": 2}]
    assert "늘어난 신호: 압류·가압류·가처분·경매개시결정 1건 → 2건" in c["summary"]
    assert any("갑구에서 어떤 등기가 추가됐는지" in line for line in c["summary"])
    fewer = compare_results(after, before)  # 줄어든 것은 경고 아님
    assert fewer["flags_increased"] == [] and fewer["alert"] is False


def test_new_trust_guides_user_to_check_letting_authority():
    after = result("위험", flags=[("TRUST_REGISTERED", "위험", 1)])
    comparison = compare_results(BEFORE, after)
    assert comparison["alert"] is True
    assert any("신탁원부" in line and "신탁회사 동의" in line for line in comparison["summary"])
    assert not any("내 보증금 순위" in line for line in comparison["summary"])


def test_owner_change_raises_alert():
    # 잔금 직전 임대인 변경 (HUG 사례 04-1). 이름 없이 소유권이전 건수·마지막 날짜로 비교
    c = compare_results(BEFORE, result("주의", flags=[("JEONSE_RIGHT_EXISTS", "주의"), ("REGISTRY_OUTDATED", "주의")],
                                        transfers=2, last_owner="2026-12-01"))
    assert c["changed"] is True and c["alert"] is True and c["ownership"]["changed"] is True
    assert c["ownership"]["ownership_transfer_count"] == {"before": 1, "after": 2}
    assert c["summary"][0].startswith("소유자가 바뀌었어요 (마지막 소유권 접수일 2017-05-10 → 2026-12-01)")

    old = {**BEFORE, "registry_summary": {k: v for k, v in BEFORE["registry_summary"].items()
                                          if k not in ("ownership_transfer_count", "last_ownership_date")}}
    c_old = compare_results(old, BEFORE)
    assert c_old["ownership"]["changed"] is False  # 예전 결과(칸 없음)는 바뀐 것으로 안 봄
    # "바뀐 것 없음"이 소유자까지 확인한 뜻으로 읽히지 않게 따로 안내 (준석님 #49 재리뷰 참고 의견)
    assert c_old["summary"][0] == "처음 분석과 비교해 등급·선순위·위험 신호가 바뀌지 않았어요."
    assert c_old["summary"][-1].startswith("처음 분석에는 소유자 정보가 없어 소유자 변경은 확인하지 못했어요.")
    assert not any("소유자 정보가 없어" in s for s in compare_results(BEFORE, BEFORE)["summary"])  # 요즘 분석은 안 붙음


def test_address_mismatch_stops_comparison():
    other = result("판단보류", flags=[("REGISTRY_ADDRESS_MISMATCH", "확인필요")], senior=900_000_000)
    c = compare_results(BEFORE, other)
    assert c["status"] == "address_mismatch" and c["changed"] is None
    assert "다른 집 등기부일 수 있어" in c["summary"][0]
    both = result("판단보류", flags=[("REGISTRY_ADDRESS_MISMATCH", "확인필요")])
    assert compare_results(both, both)["status"] == "compared"  # 처음부터 달랐으면 평소처럼 비교


def test_missing_baseline_or_unreadable_new_registry():
    assert compare_results(result("판단보류", registry="not_provided"), BEFORE)["status"] == "no_baseline"
    failed = compare_results(BEFORE, result("판단보류", registry="failed"))
    assert failed["status"] == "failed" and failed["changed"] is None
    assert failed["grade"] == {"before": "주의", "after": "판단보류"}


def test_store_adds_columns_to_old_database(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:  # 재확인 칸이 없던 예전 표
        conn.execute("""CREATE TABLE analyses (analysis_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, grade TEXT,
                        input_json TEXT NOT NULL, result_json TEXT NOT NULL, notes_json TEXT NOT NULL)""")
        conn.execute("INSERT INTO analyses VALUES ('old', '2026-11-27T10:00:00+09:00', '주의', '{}', '{}', '[]')")
    store = AnalysisStore(path)
    assert "recheck_of" not in store.get("old")
    store.save("new", "2026-12-02T10:00:00+09:00", {}, {"grade": "위험"}, [], recheck_of="old",
               comparison={"status": "compared"})
    assert store.get("new")["recheck_of"] == "old" and store.get("new")["comparison"] == {"status": "compared"}
    assert [r["recheck_of"] for r in store.list_recent()] == ["old", None]


@pytest.fixture
def client():
    """등기부 파일 내용에 따라 다른 등기부 결과를 돌려주고, 등급 모듈도 그 결과를 그대로 쓰는 가짜 엔진."""
    registries = {
        b"before": {"data_status_item": {"part": "registry", "status": "ok"}, "senior": 148_000_000, "mortgage": 1},
        b"after": {"data_status_item": {"part": "registry", "status": "ok"}, "senior": 268_000_000, "mortgage": 2},
        b"bad": {"data_status_item": {"part": "registry", "status": "failed"}},
    }

    def build(*, registry, analysis_id, **kw):
        calls.result_kwargs = {"registry": registry, **kw}
        status = registry["data_status_item"]["status"] if registry else "not_provided"
        if status != "ok":
            return {**result("판단보류", registry=status), "analysis_id": analysis_id}
        worse = registry["mortgage"] > 1
        return {**result("위험" if worse else "주의", senior=registry["senior"],
                         counts={"mortgage": registry["mortgage"]},
                         flags=[("OWNERSHIP_RESTRICTED", "위험")] if worse else []), "analysis_id": analysis_id}

    calls = Calls()
    store = AnalysisStore(":memory:")
    engine = replace(fake_engine(calls), analyze_registry=lambda src, **kw: registries[src], build_analysis_result=build)
    app.dependency_overrides[get_analysis_engine] = lambda: engine
    app.dependency_overrides[get_analysis_store] = lambda: store
    yield logged_in_client(), calls
    app.dependency_overrides.clear()


def _create(http, registry: bytes | None):
    files = [("registry_file", ("등기부.pdf", registry, "application/pdf"))] if registry else None
    data = {"address": "가상 주소", "property_type": "연립다세대", "deposit": "150000000", "other_tenant_deposits": "0"}
    res = http.post("/api/analyses", data=data, files=files)
    assert res.status_code == 201, res.text
    return res.json()["analysis_id"]


def _recheck(http, analysis_id, registry: bytes):
    return http.post(f"/api/analyses/{analysis_id}/recheck",
                     files=[("registry_file", ("새등기부.pdf", registry, "application/pdf"))])


def test_recheck_saves_new_analysis_linked_to_first(client):
    http, calls = client
    first = _create(http, b"before")
    res = _recheck(http, first, b"after")
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["recheck_of"] == first
    assert body["input"]["deposit"] == 150_000_000 and body["input"]["other_tenant_deposits"] == 0  # 처음 입력값 그대로
    assert calls.result_kwargs["other_tenant_deposits"] == 0
    c = body["comparison"]
    assert c["status"] == "compared" and c["alert"] is True
    assert c["grade"] == {"before": "주의", "after": "위험"}
    assert any("계약서는 다시 분석하지 않았어요" in n for n in body["notes"])

    saved = http.get(f"/api/analyses/{body['analysis_id']}").json()
    assert saved["recheck_of"] == first and saved["comparison"] == c
    assert "recheck_of" not in http.get(f"/api/analyses/{first}").json()  # 처음 분석은 그대로
    listed = http.get("/api/analyses").json()
    assert [(r["analysis_id"], r["recheck_of"]) for r in listed[:2]] == [(body["analysis_id"], first), (first, None)]


def test_recheck_without_baseline_or_unreadable(client):
    http, _ = client
    assert _recheck(http, _create(http, None), b"after").json()["comparison"]["status"] == "no_baseline"
    assert _recheck(http, _create(http, b"before"), b"bad").json()["comparison"]["status"] == "failed"


def test_recheck_rejects_bad_requests(client):
    http, _ = client
    assert _recheck(http, "nope", b"after").status_code == 404
    first = _create(http, b"before")
    assert http.post(f"/api/analyses/{first}/recheck").status_code == 422  # 등기부 필수
    heic = http.post(f"/api/analyses/{first}/recheck", files={"registry_file": ("a.heic", b"x", "image/heic")})
    assert heic.status_code == 415
