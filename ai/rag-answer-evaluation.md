# Gemini 단독과 RAG 답변 비교

공개 질문 10개를 같은 Gemini 모델에 두 번씩 보내는 평가입니다. 한 번은 질문만, 한 번은 BM25가 가져온 공개 자료를 함께 제공합니다. 시연용 카드의 등급 판정이나 정해진 설명 조합을 바꾸지 않는 별도 평가입니다.

백엔드 폴더에서 시연 프로젝트의 기존 키와 모델 설정을 사용합니다.

```text
python -m app.services.evaluate_rag_answers --case new-tenant-condition --out rag-eval-new-tenant-condition.json
python -m app.services.evaluate_rag_answers --out rag-eval-all.json
```

첫 명령은 2회, 두 번째 명령은 20회 호출합니다. 전체 실행 전 프로젝트의 호출 한도를 확인합니다. `--out`을 주면 화면 출력과 같은 JSON이 지정한 파일에도 저장됩니다. 위 예시의 `backend/rag-eval-*.json`은 Git에서 제외됩니다. 결과에는 질문·답변·출처 ID 등의 평가 정보가 기록되며 키는 포함되지 않습니다.

검토자는 각 답변에 대해 다음 세 가지를 확인합니다.

1. **질문에 답하는가** — 필요한 확인 행동이나 핵심 요건이 들어 있는가.
2. **답변이 자료와 맞는가** — 적용 범위를 생략하거나 지원되지 않는 법률 결론을 추가하지 않았는가.
3. **출처가 맞는가** — 기대 출처를 인용했는지, RAG 답변이 주어진 후보 밖의 ID를 인용했는지 확인합니다. 같은 내용의 다른 출처도 검토자가 판정할 수 있습니다.

ID 일치 여부는 자동 표시합니다. 답변이 사실과 맞는지는 사람이 원문을 대조해 평가합니다. 

## 실제 실행 기록

PR #74 리뷰에서 `dce025d`의 `new-tenant-condition` 한 문항을 `gemini-3.5-flash-lite`로 실행했습니다. 두 호출 모두 `status: ok`였습니다.

- Gemini 단독은 보증금 반환에 관한 답변을 냈고 출처를 인용하지 않았습니다.
- RAG는 BM25가 `qna:2465`, `qna:2461`, `qna:2481`을 반환하고 기대 출처 `qna:2464`를 놓쳐, 주어진 자료에서 답을 찾을 수 없다고 응답했습니다.

위 실제 Gemini 실행은 `dce025d` 기준입니다. #80의 BM25로 같은 질문을 검색만 다시 실행했을 때 기대 출처 `qna:2464`가 1위에 나왔습니다. 수정 후 Gemini 답변은 아직 재측정하지 않았습니다. 답변의 법률적 정확성이나 전체 비교 성능은 별도로 평가합니다.

## 검색기 비교

Gemini를 호출하지 않고 같은 문항의 상위 3개 출처를 비교할 수 있습니다.

```text
python -m app.services.evaluate_rag_answers --case new-tenant-condition --retrieval-only
python -m app.services.evaluate_rag_answers --case new-tenant-condition --retrieval hybrid --retrieval-only
python -m app.services.evaluate_rag_answers --case new-tenant-condition --retrieval rerank --retrieval-only
```

하이브리드와 리랭킹은 [로컬 BGE 모델 준비](hybrid-search.md)가 필요합니다. 평가 명령은 모델이 없으면 오류를 표시합니다. 시연 서버의 기존 BM25 대체 동작과 달리 평가 결과에 다른 검색기가 사용된 것처럼 기록되는 일을 막습니다. `--retrieval-only`를 빼면 같은 검색기로 Gemini 답변까지 수집합니다.

추가 질문 8건도 같은 도구로 검색과 답변을 평가할 수 있습니다. 백엔드 폴더에서 실행합니다.

```text
python -m app.services.evaluate_rag_answers --cases ../ai/eval/retrieval_followup_cases.json --retrieval-only --out rag-eval-followup.json
```

`--retrieval-only`를 빼면 이 질문 세트로 Gemini 단독과 RAG 답변도 비교합니다. 실제 검색 결과 요약은 [후속 평가 기록](eval/retrieval-followup.md)을 참고하세요.
