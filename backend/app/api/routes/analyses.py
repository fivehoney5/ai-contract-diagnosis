"""분석 요청 API. 업로드한 문서와 입력값으로 document/ 모듈을 돌려 결과를 저장하고 돌려줍니다.

모든 요청은 로그인이 필요하고(Authorization: Bearer <토큰>), 자기 분석만 조회·재확인할 수 있습니다.
"""

import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from app.api.deps import get_analysis_engine, get_analysis_store, get_current_user
from app.core.config import get_settings
from app.services.analysis_engine import AnalysisEngine, AnalysisInput
from app.services.analysis_store import AnalysisStore
from app.services.auth_store import User
from app.services.recheck_compare import compare_results

router = APIRouter(prefix="/analyses", tags=["analyses"])

Engine = Annotated[AnalysisEngine, Depends(get_analysis_engine)]
Store = Annotated[AnalysisStore, Depends(get_analysis_store)]
CurrentUser = Annotated[User, Depends(get_current_user)]

# 사진은 OCR 모듈(PIL)이 열 수 있는 형식만 받습니다. HEIC는 PIL이 열지 못해 받지 않습니다.
DOCUMENT_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/webp"}


def _read_upload(upload: UploadFile, label: str, allowed: set[str] = DOCUMENT_TYPES) -> bytes:
    if upload.content_type not in allowed:
        hint = " 아이폰 HEIC 사진은 JPG로 바꿔서 올려 주세요." if upload.content_type in {"image/heic", "image/heif"} else ""
        raise HTTPException(415, f"{label}: 받지 않는 파일 형식이에요 ({upload.content_type}). PDF, JPG, PNG, WEBP만 올려 주세요.{hint}")
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = upload.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"{label}: 파일이 {get_settings().max_upload_mb}MB를 넘어요. 더 작은 파일로 올려 주세요.")
    if not data:
        raise HTTPException(400, f"{label}: 빈 파일이에요. 파일을 다시 골라 주세요.")
    return data


# async가 아닌 def라서 FastAPI가 스레드에서 돌립니다 (PDF 읽기·외부 API 호출이 이벤트 루프를 막지 않음).
@router.post("", status_code=201)
def create_analysis(
    engine: Engine,
    store: Store,
    user: CurrentUser,
    address: Annotated[str, Form(description="주소. 예: 서울 강남구 테헤란로 152 101동 1203호")],
    property_type: Annotated[str, Form(description="아파트 / 오피스텔 / 연립다세대")],
    deposit: Annotated[int, Form(gt=0, description="보증금(원)")],
    area_m2: Annotated[float | None, Form(gt=0, description="전용면적(㎡). 없으면 등기부 값을 씀")] = None,
    dong_nm: Annotated[str | None, Form(description="동. 주소에 없을 때만")] = None,
    ho_nm: Annotated[str | None, Form(description="호. 주소에 없을 때만")] = None,
    other_tenant_deposits: Annotated[
        int | None,
        Form(ge=0, description="다가구 등에서 다른 세대 보증금 합계(원). 확정일자 부여현황·전입세대 열람으로 확인한 값. 넣으면 선순위에 더함"),
    ] = None,
    registry_file: Annotated[
        list[UploadFile] | None, File(description="등기사항전부증명서 PDF, 스캔본 또는 사진(여러 장 가능, 쪽 순서대로)")
    ] = None,
    contract_files: Annotated[list[UploadFile] | None, File(description="계약서 PDF 또는 사진(여러 장 가능, 쪽 순서대로)")] = None,
) -> dict[str, Any]:
    try:
        engine.check_property_type(property_type)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    data = AnalysisInput(
        address=address,
        property_type=property_type,
        deposit=deposit,
        area_m2=area_m2,
        dong_nm=dong_nm or None,
        ho_nm=ho_nm or None,
        other_tenant_deposits=other_tenant_deposits,
        registry_files=[_read_upload(f, "등기부") for f in registry_file or []],
        contract_files=[_read_upload(f, "계약서") for f in contract_files or []],
    )

    return _run_and_save(engine, store, data, user)


@router.post("/{analysis_id}/recheck", status_code=201)
def recheck_registry(
    analysis_id: str,
    engine: Engine,
    store: Store,
    user: CurrentUser,
    registry_file: Annotated[
        list[UploadFile], File(description="새로 발급한 등기사항전부증명서 PDF, 스캔본 또는 사진(여러 장 가능, 쪽 순서대로)")
    ],
    contract_files: Annotated[
        list[UploadFile] | None, File(description="계약서도 다시 분석하려면 함께 올림. 없으면 특약은 다시 보지 않음")
    ] = None,
) -> dict[str, Any]:
    """잔금 직전 등에 새로 뗀 등기부로 다시 분석하고, 처음 분석 결과와 비교합니다.

    주소·보증금 등은 처음 분석의 입력값을 그대로 씁니다. 결과는 새 분석으로 저장하고 처음 분석은 바꾸지 않습니다.
    """
    original = store.get(analysis_id, user_id=user.user_id)
    if original is None:  # 다른 사람의 분석도 있는지 알 수 없게 404로 답합니다
        raise HTTPException(404, "분석 결과가 없어요.")
    base = original["input"]
    data = AnalysisInput(
        address=base["address"],
        property_type=base["property_type"],
        deposit=base["deposit"],
        area_m2=base.get("area_m2"),
        dong_nm=base.get("dong_nm"),
        ho_nm=base.get("ho_nm"),
        other_tenant_deposits=base.get("other_tenant_deposits"),
        registry_files=[_read_upload(f, "등기부") for f in registry_file],
        contract_files=[_read_upload(f, "계약서") for f in contract_files or []],
    )
    return _run_and_save(engine, store, data, user, original=original)


def _run_and_save(engine: AnalysisEngine, store: AnalysisStore, data: AnalysisInput, user: User,
                  original: dict[str, Any] | None = None) -> dict[str, Any]:
    """분석을 돌려 저장합니다. original이 있으면 재확인으로 보고 처음 결과와 비교해 함께 저장합니다."""
    analysis_id = uuid.uuid4().hex
    created_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    output = engine.run(data, analysis_id)
    input_summary = {
        "address": data.address,
        "property_type": data.property_type,
        "deposit": data.deposit,
        "area_m2": data.area_m2,
        "dong_nm": data.dong_nm,
        "ho_nm": data.ho_nm,
        "other_tenant_deposits": data.other_tenant_deposits,
        "registry_uploaded": bool(data.registry_files),
        "registry_pages": len(data.registry_files),
        "contract_pages": len(data.contract_files),
    }
    response: dict[str, Any] = {"analysis_id": analysis_id, "created_at": created_at, "input": input_summary}
    comparison = None
    if original is not None:
        comparison = compare_results(original["result"], output.result)
        if not data.contract_files:
            output.notes.append("계약서는 다시 분석하지 않았어요. 특약은 처음 분석 결과를 참고해 주세요.")
        response.update(recheck_of=original["analysis_id"], comparison=comparison)
    store.save(analysis_id, created_at, input_summary, output.result, output.notes,
               recheck_of=original["analysis_id"] if original else None, comparison=comparison,
               user_id=user.user_id)
    response.update(result=output.result, notes=output.notes)
    return response


@router.get("")
def list_analyses(store: Store, user: CurrentUser, limit: int = Query(20, ge=1, le=100)) -> list[dict[str, Any]]:
    return store.list_recent(limit, user_id=user.user_id)


@router.get("/{analysis_id}")
def get_analysis(analysis_id: str, store: Store, user: CurrentUser) -> dict[str, Any]:
    found = store.get(analysis_id, user_id=user.user_id)
    if found is None:
        raise HTTPException(404, "분석 결과가 없어요.")
    return found
