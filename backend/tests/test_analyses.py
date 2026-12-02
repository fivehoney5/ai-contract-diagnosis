from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_analysis_engine, get_analysis_store
from app.main import app
from app.services.analysis_engine import AnalysisEngine, AnalysisInput
from app.services.analysis_store import AnalysisStore

ADDRESS_OK = {"status": "ok", "reason_code": None, "reason": None, "address": {"address_key": "1168010100-0123-0000"}}
REGISTRY_OK = {
    "data_status_item": {"part": "registry", "status": "ok", "reason_code": None, "reason": None},
    "property": {"exclusive_area_m2": 84.97},
    "senior_amount_used": 120_000_000,
}
HIDDEN_SENIOR = {"code": "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED", "level": "확인필요", "value": None, "threshold": None, "source": ""}
REGISTRY_HIDDEN = {**REGISTRY_OK, "flags": [HIDDEN_SENIOR]}  # 다가구 등: 다른 세대 선순위 보증금 확인 필요


class Calls:
    def __init__(self):
        self.price_kwargs = None
        self.result_kwargs = None
        self.contract_arg = None
        self.registry_arg = None
        self.registry_kw = None


def fake_engine(calls: Calls, *, address=ADDRESS_OK, registry=REGISTRY_OK) -> AnalysisEngine:
    def analyze_price(property_type, **kwargs):
        calls.price_kwargs = {"property_type": property_type, **kwargs}
        return {"data_status_item": {"part": "price", "status": "ok"}}

    def build(**kwargs):
        calls.result_kwargs = kwargs
        return {"analysis_id": kwargs["analysis_id"], "grade": "주의", "flags": []}

    def contract(files):
        calls.contract_arg = files
        return {"extraction_status": "ok"}

    def normalize(t):
        if t not in {"아파트", "오피스텔", "연립다세대"}:
            raise ValueError(f"지원하지 않는 유형: {t!r}")
        return t

    return AnalysisEngine(
        resolve_address=lambda text, **kw: address,
        to_price_args=lambda a: {"lawd_cd": "11680", "dong": "역삼동", "building": "123"},
        analyze_price=analyze_price,
        analyze_registry=lambda src, **kw: setattr(calls, "registry_arg", src) or setattr(calls, "registry_kw", kw) or registry,
        build_analysis_result=build,
        normalize_type=normalize,
        analyze_contract=contract,
    )


def test_engine_uses_registry_area_and_senior_amount():
    calls = Calls()
    out = fake_engine(calls).run(AnalysisInput("서울 강남구 테헤란로 152", "아파트", 300_000_000, registry_files=[b"%PDF"]), "id1")

    assert calls.registry_arg == b"%PDF"  # 한 장이면 bytes 그대로
    assert calls.registry_kw == {"property_type": "아파트"}  # 사진에 표제부가 없을 때 건물 유형 판단에 씀
    assert calls.price_kwargs["area"] == 84.97
    assert calls.price_kwargs["senior_amount_used"] == 120_000_000
    assert calls.price_kwargs["deposit"] == 300_000_000
    assert calls.price_kwargs["lawd_cd"] == "11680"
    assert calls.result_kwargs["registry"] is REGISTRY_OK
    assert calls.result_kwargs["special_terms"] is None
    assert any("등기부 값" in n for n in out.notes)


def test_engine_passes_other_tenant_deposits():
    reg = [b"%PDF"]
    calls = Calls()
    fake_engine(calls, registry=REGISTRY_HIDDEN).run(
        AnalysisInput("주소", "연립다세대", 1, other_tenant_deposits=150_000_000, registry_files=reg), "id7")
    assert calls.result_kwargs["other_tenant_deposits"] == 150_000_000

    calls = Calls()
    fake_engine(calls, registry=REGISTRY_HIDDEN).run(AnalysisInput("주소", "연립다세대", 1, registry_files=reg), "id8")
    assert calls.result_kwargs["other_tenant_deposits"] is None  # 모르면 None → 다가구면 판단보류


def test_engine_ignores_other_tenant_deposits_without_hidden_senior_flag():
    # 일반 아파트(확인 신호 없음)나 등기부가 없으면 입력값을 계산에 넘기지 않는다
    for files in ([b"%PDF"], []):
        calls = Calls()
        out = fake_engine(calls).run(
            AnalysisInput("주소", "아파트", 1, other_tenant_deposits=150_000_000, registry_files=files), "id9")
        assert calls.result_kwargs["other_tenant_deposits"] is None
        assert any("반영하지 않았습니다" in n for n in out.notes)


def test_plain_apartment_keeps_ratio_and_grade_with_other_tenant_deposits():
    # 실제 등급 모듈로: 일반 아파트에 다른 세대 보증금을 보내도 선순위 부담률과 등급이 그대로여야 한다
    real = AnalysisEngine.from_document_modules()
    registry = {"data_status_item": {"part": "registry", "status": "ok", "reason_code": None, "reason": None},
                "senior_amount_used": 0, "flags": [], "property": {"exclusive_area_m2": 84.97}}
    price = {
        "data_status_item": {"part": "price", "status": "ok", "reason_code": None, "reason": None},
        "price_card": {"deposit": 100_000_000, "senior_amount_used": 0, "estimated_price": 400_000_000,
                       "confidence": "높음", "jeonse_ratio": 0.25, "senior_burden_ratio": 0.25},
        "flags": [], "property": {},
    }
    engine = replace(
        real,
        resolve_address=lambda text, **kw: ADDRESS_OK,
        to_price_args=lambda a: {},
        analyze_registry=lambda src, **kw: registry,
        analyze_price=lambda property_type, **kw: price,
        enrich_report=None,
    )

    def run(other):
        data = AnalysisInput("주소", "아파트", 100_000_000, other_tenant_deposits=other, registry_files=[b"%PDF"])
        return engine.run(data, "apt").result

    base, sent = run(None), run(250_000_000)  # 2.5억이 더해지면 87.5% → 위험이 되는 값
    assert sent["price_card"]["senior_burden_ratio"] == base["price_card"]["senior_burden_ratio"] == 0.25
    assert sent["price_card"]["senior_amount_used"] == base["price_card"]["senior_amount_used"] == 0
    assert sent["grade"] == base["grade"] == "안전"


def test_real_risk_module_uses_other_tenant_deposits():
    real = AnalysisEngine.from_document_modules()
    hidden = {"code": "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED", "level": "확인필요", "value": None, "threshold": None, "source": ""}
    price = {
        "data_status_item": {"part": "price", "status": "ok", "reason_code": None, "reason": None},
        "price_card": {"deposit": 100_000_000, "senior_amount_used": 0, "estimated_price": 400_000_000,
                       "confidence": "높음", "jeonse_ratio": 0.25, "senior_burden_ratio": 0.25},
        "flags": [], "property": {},
    }
    registry = {"data_status_item": {"part": "registry", "status": "ok", "reason_code": None, "reason": None},
                "senior_amount_used": 0, "flags": [hidden], "property": {}}

    def run(other):
        return real.build_analysis_result(price=price, registry=registry, analysis_id="x", other_tenant_deposits=other)

    assert run(None)["grade"] == "판단보류"  # 다른 세대 보증금을 모르면 판단보류
    assert run(0)["grade"] == "안전"  # 없다고 입력하면 등기부 선순위만으로 판정
    ok = run(250_000_000)  # (0 + 2.5억 + 1억) / 4억 = 87.5% → 위험
    assert ok["price_card"]["senior_amount_used"] == 250_000_000
    assert ok["price_card"]["senior_burden_ratio"] == 0.875
    assert ok["grade"] == "위험"


def test_engine_skips_price_without_area_or_address():
    calls = Calls()
    out = fake_engine(calls).run(AnalysisInput("주소", "아파트", 1), "id2")
    assert calls.price_kwargs is None and calls.result_kwargs["price"] is None
    assert any("전용면적" in n for n in out.notes)

    calls = Calls()
    failed = {"status": "failed", "reason_code": "ADDRESS_NOT_FOUND", "address": None}
    fake_engine(calls, address=failed).run(AnalysisInput("주소", "아파트", 1, area_m2=59.0), "id3")
    assert calls.price_kwargs is None
    assert calls.result_kwargs["address"] is failed


def test_engine_passes_registry_photos_as_list():
    calls = Calls()
    fake_engine(calls).run(AnalysisInput("주소", "아파트", 1, registry_files=[b"p1", b"p2"]), "id6")
    assert calls.registry_arg == [b"p1", b"p2"]


def test_engine_passes_contract_pages():
    calls = Calls()
    fake_engine(calls).run(AnalysisInput("주소", "아파트", 1, contract_files=[b"a", b"b"]), "id4")
    assert calls.contract_arg == [b"a", b"b"]
    assert calls.result_kwargs["special_terms"] == {"extraction_status": "ok"}

    calls = Calls()
    fake_engine(calls).run(AnalysisInput("주소", "아파트", 1), "id5")
    assert calls.contract_arg is None and calls.result_kwargs["special_terms"] is None


def test_real_risk_module_holds_grade_when_address_fails():
    real = AnalysisEngine.from_document_modules()
    failed = {"status": "failed", "reason_code": "ADDRESS_NOT_FOUND", "reason": "일치하는 주소가 없습니다", "address": None}
    engine = replace(real, resolve_address=lambda text, **kw: failed)  # 네트워크 없이 실제 등급 모듈만 확인

    result = engine.run(AnalysisInput("없는 주소", "아파트", 100_000_000), "real-1").result

    assert result["analysis_id"] == "real-1"
    assert result["grade"] == "판단보류"
    parts = {i["part"]: i for i in result["data_status"]["items"]}
    assert parts["price"]["reason_code"] == "ADDRESS_NOT_FOUND"
    assert parts["registry"]["status"] == "not_provided"


@pytest.fixture
def client():
    calls = Calls()
    store = AnalysisStore(":memory:")
    app.dependency_overrides[get_analysis_engine] = lambda: fake_engine(calls)
    app.dependency_overrides[get_analysis_store] = lambda: store
    yield TestClient(app), calls
    app.dependency_overrides.clear()


def test_create_then_get_analysis(client):
    http, calls = client
    response = http.post(
        "/api/analyses",
        data={"address": "서울 강남구 테헤란로 152", "property_type": "아파트", "deposit": "300000000"},
        files=[
            ("registry_file", ("등기부1.jpg", b"reg1", "image/jpeg")),
            ("registry_file", ("등기부2.png", b"reg2", "image/png")),
            ("contract_files", ("1.jpg", b"img1", "image/jpeg")),
            ("contract_files", ("2.jpg", b"img2", "image/jpeg")),
        ],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["result"]["grade"] == "주의"
    assert body["input"]["registry_uploaded"] is True
    assert body["input"]["registry_pages"] == 2
    assert calls.registry_arg == [b"reg1", b"reg2"]
    assert body["input"]["contract_pages"] == 2
    assert calls.contract_arg == [b"img1", b"img2"]

    got = http.get(f"/api/analyses/{body['analysis_id']}").json()
    assert got["result"] == body["result"]
    assert got["notes"] == body["notes"]
    listed = http.get("/api/analyses").json()
    assert listed[0]["analysis_id"] == body["analysis_id"] and listed[0]["grade"] == "주의"


def test_create_rejects_bad_input(client):
    http, _ = client
    base = {"address": "주소", "property_type": "아파트", "deposit": "1"}
    assert http.post("/api/analyses", data={**base, "property_type": "상가"}).status_code == 422
    assert http.post("/api/analyses", data={**base, "deposit": "0"}).status_code == 422
    wrong = http.post("/api/analyses", data=base, files={"registry_file": ("a.txt", b"hi", "text/plain")})
    assert wrong.status_code == 415
    heic = http.post("/api/analyses", data=base, files={"registry_file": ("a.heic", b"x", "image/heic")})
    assert heic.status_code == 415 and "JPG" in heic.json()["detail"]
    single_pdf = http.post("/api/analyses", data=base, files={"registry_file": ("a.pdf", b"%PDF", "application/pdf")})
    assert single_pdf.status_code == 201 and single_pdf.json()["input"]["registry_pages"] == 1
    assert http.get("/api/analyses/nope").status_code == 404

def test_engine_adds_report_before_persistence():
    from ai.report_cards import enrich_analysis_result

    def build(**kwargs):
        return {
            "analysis_id": kwargs["analysis_id"],
            "grade": "주의",
            "flags": [{"code": "SENIOR_BURDEN_HIGH", "level": "주의", "value": 0.7467}],
            "price_card": {"deposit": 200_000_000, "senior_amount_used": 24_000_000,
                           "estimated_price": 300_000_000, "senior_burden_ratio": 0.7467},
        }

    engine = replace(fake_engine(Calls()), build_analysis_result=build, enrich_report=enrich_analysis_result)
    result = engine.run(AnalysisInput("가상 주소", "아파트", 200_000_000), "sample-card").result
    store = AnalysisStore(":memory:")
    store.save("sample-card", "2026-11-26T14:00:00+09:00", {}, result, [])
    saved = store.get("sample-card")
    assert saved["result"] == result
    assert result["grade"] == "주의"
    assert result["report_cards"][0]["code"] == "SENIOR_BURDEN_HIGH"
    assert "74.67%" in result["report_cards"][0]["description"]


def _multi_household_engine(calls: Calls, *, hidden_flag: bool = True) -> AnalysisEngine:
    """실제 등급 모듈 + 다가구 등기부(다른 세대 보증금 확인 신호)를 돌려주는 가짜 시세·등기부.
    hidden_flag=False면 집합건물(신호 없음) 등기부."""
    real = AnalysisEngine.from_document_modules()
    hidden = {"code": "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED", "level": "확인필요", "value": None, "threshold": None,
              "source": "테스트"}
    registry = {
        "data_status_item": {"part": "registry", "status": "ok", "reason_code": None, "reason": None},
        "property": {"address_display": "가상 주소", "exclusive_area_m2": 29.8},
        "senior_amount_used": 0,
        "registry_card": {"senior_amount_total": 0, "senior_amount_complete": True, "senior_amount_missing_count": 0,
                          "counts": {}},
        "flags": [hidden] if hidden_flag else [],
        "detail": None,
    }

    def analyze_price(property_type, **kw):
        calls.price_kwargs = kw
        senior, deposit, price = kw["senior_amount_used"], kw["deposit"], 400_000_000
        return {
            "data_status_item": {"part": "price", "status": "ok", "reason_code": None, "reason": None},
            "property": {"housing_type": property_type, "exclusive_area_m2": kw["area"]},
            "price_card": {"deposit": deposit, "senior_amount_used": senior, "estimated_price": price,
                           "sample_count": 4, "confidence": "높음", "jeonse_ratio": round(deposit / price, 4),
                           "senior_burden_ratio": round((senior + deposit) / price, 4)},
            "flags": [],
            "detail": None,
        }

    terms = {"extraction_status": "ok", "masked": True, "page": 2, "section_text": "1. 가상 특약"}
    return replace(
        real,
        resolve_address=lambda text, **kw: ADDRESS_OK,
        to_price_args=lambda a: {"lawd_cd": "11500", "dong": "가상동", "building": "1"},
        analyze_price=analyze_price,
        analyze_registry=lambda src, **kw: registry,
        analyze_contract=lambda files: terms,
        enrich_report=None,
    )


def test_other_tenant_deposits_lifts_multi_household_hold():
    base = dict(address="가상 주소", property_type="연립다세대", deposit=200_000_000,
                registry_files=[b"%PDF"], contract_files=[b"%PDF"])

    unknown = _multi_household_engine(Calls()).run(AnalysisInput(**base), "m1")
    assert unknown.result["grade"] == "판단보류"  # 다가구인데 다른 세대 보증금을 모름
    assert unknown.result["price_card"]["other_tenant_deposits"] is None

    # 시세 4억, 보증금 2억, 등기부 선순위 0 + 다른 세대 1억 -> (1억+2억)/4억 = 0.75 주의
    known = _multi_household_engine(Calls()).run(AnalysisInput(**base, other_tenant_deposits=100_000_000), "m2")
    card = known.result["price_card"]
    assert card["other_tenant_deposits"] == 100_000_000
    assert card["senior_amount_used"] == 100_000_000
    assert card["senior_burden_ratio"] == 0.75
    assert known.result["grade"] == "주의"
    assert any("100,000,000원" in n for n in known.notes)


def test_other_tenant_deposits_note_for_collective_building():
    # 집합건물(다른 세대 확인 신호 없음)은 다른 세대 보증금이 이 집 선순위가 아니라서 반영하지 않는다고 안내
    out = _multi_household_engine(Calls(), hidden_flag=False).run(
        AnalysisInput("가상 주소", "아파트", 200_000_000, other_tenant_deposits=100_000_000,
                      registry_files=[b"%PDF"], contract_files=[b"%PDF"]), "c1")
    assert any("반영하지 않았습니다" in n for n in out.notes)
    assert not any("더해 계산했습니다" in n for n in out.notes)
    card = out.result["price_card"]  # 안내뿐 아니라 실제 계산에도 더하지 않아야 한다
    assert card["other_tenant_deposits"] is None
    assert card["senior_amount_used"] == 0 and card["senior_burden_ratio"] == 0.5


def test_other_tenant_note_cases():
    from app.services.analysis_engine import _other_tenant_note

    hidden = {"flags": [{"code": "HIDDEN_SENIOR_CLAIM_CHECK_NEEDED"}]}
    assert "더해 계산했습니다" in _other_tenant_note({**hidden, "price_card": {"senior_amount_used": 1}}, 1)
    assert "넣지 못했습니다" in _other_tenant_note({**hidden, "price_card": {"senior_amount_used": None}}, 1)
    assert "반영하지 않았습니다" in _other_tenant_note({"flags": [], "price_card": {"senior_amount_used": 1}}, 1)


def test_create_accepts_other_tenant_deposits(client):
    http, calls = client
    base = {"address": "주소", "property_type": "연립다세대", "deposit": "200000000"}
    ok = http.post("/api/analyses", data={**base, "other_tenant_deposits": "100000000"})
    assert ok.status_code == 201, ok.text
    assert ok.json()["input"]["other_tenant_deposits"] == 100_000_000  # 입력값은 그대로 기록
    assert calls.result_kwargs["other_tenant_deposits"] is None  # 등기부에 다른 세대 확인 신호가 없어 계산에는 안 씀
    assert any("반영하지 않았습니다" in n for n in ok.json()["notes"])
    assert http.get(f"/api/analyses/{ok.json()['analysis_id']}").json()["input"]["other_tenant_deposits"] == 100_000_000

    assert http.post("/api/analyses", data=base).json()["input"]["other_tenant_deposits"] is None
    assert http.post("/api/analyses", data={**base, "other_tenant_deposits": "-1"}).status_code == 422
    assert http.post("/api/analyses", data={**base, "other_tenant_deposits": "0"}).status_code == 201  # 다른 세대 없음
