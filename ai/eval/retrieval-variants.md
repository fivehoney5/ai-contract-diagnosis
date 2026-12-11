# 같은 조문을 다른 표현으로 찾는 실험

기준 커밋 58dac5f의 BM25와 법령 질의 확장 적용 후의 BM25를 동일 자료로 비교했다. 출처 유형을 미리 지정하고 상위 세 결과에 기대 ID가 하나 이상 들어오면 적중으로 센다. MRR은 첫 적중 순위의 역수를 평균하며 3위 밖은 0으로 처리한다.

| 질문 묶음 | 이전 적중 | 변경 후 적중 | 이전 MRR | 변경 후 MRR |
|---|---:|---:|---:|---:|
| 기존 개발용 | 10/10 | 10/10 | .950 | .950 |
| 기존 후속 | 8/8 | 8/8 | .917 | .917 |
| 기존 별도 probe | 3/6 | 3/6 | .417 | .417 |
| extension 법률 용어 포함 | 12/12 | 12/12 | .958 | 1.000 |
| plain 일상어, 규칙 조정에 사용 | 1/12 | 12/12 | .028 | .944 |
| check 다른 표현, 규칙 작성 후 추가 | 4/12 | 9/12 | .292 | .708 |

세 묶음은 주택임대차보호법 12개 조문에 대해 표현만 바꾼 합성 질문이다. check는 같은 주제의 추가 점검이며 독립적인 사용자 평가가 아니다. 기대 ID는 팀원 교차 검토 전이다. 결과는 질문 검색 범위에 한정한다. 실제 리포트는 위험 신호별로 정해진 검색어를 사용한다.

check에서 놓친 질문은 12개월 계약, 여행 기간 숙소, 이사 전 미반환 기록이다. 기존 probe에서도 다른 세대 전세금 두 질문과 이사 전 권리 유지 한 질문을 계속 놓쳤다. 법률 용어가 빠지거나 질문만으로 쟁점을 확정하기 어려운 경우가 남는다. 추가 조정 전 팀원에게 새 질문과 기대 출처를 따로 받아 검증한다.

## 재현

저장소 루트에서 아래 명령을 실행한다. 이전 점수는 같은 JSON을 기준 커밋의 평가기에 전달해 얻었다.

```powershell
python -m ai.evaluate_retrieval --cases ai/eval/retrieval_check_cases.json
python -m ai.evaluate_retrieval --cases ai/eval/retrieval_plain_cases.json
python -m ai.evaluate_retrieval --cases ai/eval/retrieval_extension_cases.json
python -m unittest discover -s ai/tests
```

## 답변 검토

기존 공개 질문 결과 파일 4개로 집계기를 확인했다. 초기 10문항은 양쪽 모두 응답한 8쌍, RAG 응답 중 후보 안의 기대 ID 인용 9/9, 후보 밖 인용 0/9였다. 이후 프롬프트 v2 세 파일은 각 1쌍, 기대 ID 인용 합계 3/3이었다. 실행 조건이 달라 합산하지 않는다. 기존 내용 판정은 [답변 대조 기록](../rag-answer-evaluation.md)을 참조한다.

### Windows PowerShell에서 답변 수집

저장소 루트에서 백엔드 의존성을 설치한 Python 환경을 사용한다. 루트의 `.env`에 모델과 키를 설정해야 한다. 아래 명령은 공개 평가 질문 12개로 외부 모델을 최대 24회 호출한다. 비용과 호출 한도를 확인한다. **검색만 확인할 때는 위의 재현 명령만 실행한다.**

```powershell
$runId = [guid]::NewGuid().ToString("N")
$answers = Join-Path $env:TEMP "rag-answers-$runId.json"
$review = Join-Path $env:TEMP "rag-review-$runId.json"
Push-Location .\backend
try {
    python -m app.services.evaluate_rag_answers --cases ..\ai\eval\retrieval_check_cases.json --timeout 30 --out "$answers"
} finally {
    Pop-Location
}
if (Test-Path -LiteralPath $answers) {
    python -m ai.review_answers "$answers" --prepare "$review"
    if ($LASTEXITCODE -eq 0) { Write-Output "검토 파일 $review" }
}
```

실행마다 새 파일명을 사용한다. 일부 호출이 실패해도 결과 파일이 생성되면 검토 양식을 만들 수 있다. 출력된 검토 파일을 편집기에 열고 아래 기준에 따라 각 답변의 `review`를 채워 UTF-8로 저장한다. 같은 PowerShell 창에서 다음 명령으로 집계한다. 새 창을 열었다면 `$review`에 출력된 검토 파일의 전체 경로를 다시 지정한다.

```powershell
python -m ai.review_answers "$review"
```

검토자는 질문과 원문을 읽고 각 답변의 review에 true 또는 false를 기록한다. 보류는 null로 남기고 note에 판정 이유와 대조한 조항을 적는다.

- direct는 질문의 핵심에 직접 답했는지 본다.
- unsupported는 원문에서 뒷받침되지 않는 주장을 하나라도 추가했는지 본다. 인용이 없는 단독 답변도 같은 원문으로 확인한다.
- citation_support는 RAG가 인용한 후보가 답변의 핵심 주장과 조건을 실제로 뒷받침하는지 본다. 기대 ID 적중과 별도로 평가한다.

인용 ID 지표의 분모는 RAG 응답 성공 건수다. 내용 지표는 양쪽이 모두 성공하고 모든 항목을 검토한 쌍에 한한다. 검토 대기 쌍이 있거나 단독의 근거 없는 주장 건수가 0이면 절반 감소 판정은 null이다. 호출 실패 건수와 검토 분모를 함께 공개한다.
