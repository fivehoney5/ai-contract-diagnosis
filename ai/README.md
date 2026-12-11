# AI 및 RAG

지식베이스 정제, 근거 검색, 특약 분석과 수정안, 리포트 설명 및 답변 품질 평가를 담당합니다.

## 특약 확인 카드

팀의 분석 결과에서 `SPECIAL_TERMS_CHECK_NEEDED`가 있으면 특약 원본 확인을 안내합니다.
이 카드의 판단은 문서 추출 결과에서 오므로 공개 근거 목록은 비어 있습니다.
잔금 전 등기부 확인 안내는 별도 항목에서 다룹니다.

```powershell
Get-Content -Raw -Encoding UTF8 docs/examples/analysis-result-failed.json | python -X utf8 -m ai.report_cards
```

서버에서는 `build_report(analysis)["report_cards"]`를 분석 결과에 추가할 수 있습니다.
[가상 응답 예시](examples/first-report-example.json)를 참고하세요.

## 서버 연동

분석 결과 저장 전에 해당 카드가 `result.report_cards`에 추가됩니다. 이전 결과에서 필드가 없으면 빈 목록으로 표시합니다.

## 등기부 재확인 근거 검색

문서 분석 결과에 `REGISTRY_OUTDATED`가 들어오면, AI 모듈이 [공개 안내 자료](../data/knowledge_base/guides/registry-recheck.jsonl)에서 BM25로 근거를 찾습니다. 자료의 요약문으로 설명을 구성하고 원문 링크와 `text_type: paraphrase`를 반환합니다. 근거가 없으면 최신 등기부 확인 안내만 반환합니다. 특약 추출 실패 카드에는 이 근거가 붙지 않습니다.

검색에는 코드에 정의된 질문과 공개 자료만 사용합니다. 등기부·계약서 원문이나 외부 LLM 호출은 필요하지 않습니다. 기존 전체 등급은 그대로 유지합니다.

```text
python -m unittest discover -s ai/tests -v
```

## 설명 선택과 가상 특약 검토

`enrich_analysis_result(analysis, select_explanation=...)`는 신탁등기 설명을 고르는 선택적 함수 연결을 지원합니다.
선택 함수에는 신호 코드와 공개 자료 후보만 전달합니다. 후보의 ID를 반환하면 해당 공개 요약을 카드에 표시합니다.
응답 형식이 틀리거나 호출이 실패하면 기존 공개 요약으로 돌아갑니다. 기본 서버 연결은 기존과 같이 동작합니다.

가상 특약 검토는 `python -m ai.demo_clause_review balance_only`로 실행합니다.
현재는 미리 정한 시나리오 세 가지를 받는 독립 시연 기능입니다. 실제 계약서 OCR 결과와 분석 API에는 연결되지 않습니다.

## 추출된 특약 텍스트 검토

`ai.clause_review.review_extracted_clause(special_terms)`는 분석 결과의 기본특약·추가특약 텍스트를 서버 내부에서 확인합니다. 첫 범위는 담보권 제한 기간의 사전 검증 문구 두 가지입니다. 두 구역의 상태가 확인되면 사전 검증 문구와 2023 표준계약서 기본특약 ①을 점검합니다. 표준계약서 기본특약 ②의 위반 시 조치는 제한 기간 판정에서 제외합니다. 상충하는 문구나 읽기 실패가 있으면 원본 확인을 안내합니다.

팀 분석 JSON에서 시험하려면 저장소 루트에서 실행합니다.

```powershell
Get-Content -Raw -Encoding UTF8 docs/examples/analysis-result-failed.json | python -X utf8 -m ai.clause_review
```

분석 결과 저장 전에 호출되며, 추출 결과가 있는 새 분석의 생성·상세 조회 응답에서 `result.clause_review`로 반환됩니다. 이전 분석과 특약 입력이 없는 분석은 이 필드가 없을 수 있습니다. 외부 모델 호출은 없습니다.

## 다른 세대 보증금과 보증금 반환 시기

`HIDDEN_SENIOR_CLAIM_CHECK_NEEDED`에는 전입세대와 보증금 금액의 확인 방법을 구분해 안내합니다. 보증금 금액 안내의 출처는 수집한 주택임대차보호법·시행령 레코드에서 찾습니다.

읽을 수 있는 특약에 새 임차인 입주·계약을 기다리거나 반환을 미루는 표현이 있으면 원본 확인을 안내하고 백문백답 근거를 붙입니다. 같은 계약서에 담보권 제한 문구가 있어도 반환 조건 확인을 우선 안내합니다. 두 기능은 검토한 레코드 ID로 공개 자료를 찾으며, 링크나 레코드가 없으면 기본 안내를 표시합니다.

[질문 표현별 검색 비교와 답변 검토 방법](eval/retrieval-variants.md)
