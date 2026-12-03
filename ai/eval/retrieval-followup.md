# 새 표현으로 근거 검색 다시 확인하기

기존 검색 평가 질문을 수정에 사용한 뒤, 다른 표현에서 결과가 어떻게 달라지는지 살피기 위한 소규모 추가 평가입니다. 기대 출처는 기존 공개 자료에서 골랐습니다. 첫 번째 평가 문항 원문은 포함하지 않았지만 주제와 출처 일부는 겹칩니다.

```text
python -m ai.evaluate_retrieval --cases ai/eval/retrieval_followup_cases.json --limit 3
python -m ai.evaluate_retrieval --cases ai/eval/retrieval_followup_cases.json --limit 3 --rerank
```

| 검색 방식 | Hit@3 | MRR@3 |
| --- | ---: | ---: |
| 기존 BM25 | 4/8 | 0.417 |
| #78 검색어 보강 | 4/8 | 0.417 |

새 세입자 조건 질문 두 건은 두 검색 방식 모두 기대 출처를 찾았습니다. 새 평가에서 양쪽 공통으로 놓친 질문은 묵시적 갱신, 보증금 증액, 임대인 정보 제시, 임차권등기명령 신청입니다. 이 네 건은 실제 BGE 검색과 리랭킹 결과를 확인할 비교 사례로 남겨 둡니다. 이 결과는 출처 검색을 측정하며 Gemini 답변 정확성은 포함하지 않습니다.
