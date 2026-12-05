# 공개 근거 하이브리드 검색

법령 조문과 백문백답을 자료군별로 검색합니다. 제목·본문 BM25와 로컬 BGE-M3 임베딩의 코사인 유사도 검색 결과를 순위로 결합합니다. 선택적으로 BGE Reranker가 질문과 후보 문서를 다시 비교합니다.

저장소 루트에서 아래 명령을 실행하면 같은 질문에 대한 BM25와 하이브리드 결과가 함께 표시됩니다.

```text
python -m pip install sentence-transformers
python -m ai.hybrid_search law "확정일자 부여현황 다른 세대 보증금 임대차 정보제공" --limit 3
python -m ai.hybrid_search qna "보증금을 못 받았는데 이사를 가야 합니다" --limit 3 --rerank
python -m unittest discover -s ai/tests -p test_hybrid_search.py -v
```

첫 실행에는 모델 가중치를 내려받습니다. 공개 코퍼스의 임베딩은 실행별로 메모리에 만들며, 같은 Python 검색 객체에서 질문을 바꿔 다시 검색할 때 재사용합니다. 모델은 로컬에서 추론합니다. 분석 API에서는 `RAG_SEARCH_MODE`로 검색 방식을 선택합니다. 아래 비교는 모델 로딩에 실패하면 종료되므로 BM25 대체 결과가 BGE 점수에 섞이지 않습니다.

가상 벡터 테스트로 의미 검색 후보의 포함, BM25와 순위 결합, 리랭킹, 빈 질문 및 잘못된 벡터 처리를 검증했습니다. 실제 모델 검색 품질 비교에서는 동일 질문과 검토한 출처 ID를 사용하고, 상위 3건에 기대 출처가 있는지와 첫 기대 출처 순위를 확인합니다. 이 평가는 검색 평가이며, LLM 단독 대비 RAG 답변 품질은 별도로 측정합니다.

## 동일 문항으로 실측하기

저장소 루트에서 실행합니다. `--rerank` 한 번으로 BM25, BGE-M3 하이브리드, BGE 리랭킹의 Hit@3·MRR@3·평균 재현율과 문항별 순위를 확인할 수 있습니다. 개발 중 사용한 10문항과 별도 표현 6문항의 결과를 따로 저장합니다.

```text
python -m ai.evaluate_retrieval --limit 3 --rerank > bge-development.json
python -m ai.evaluate_retrieval --cases ai/eval/retrieval_probe_cases.json --limit 3 --rerank > bge-probe.json
```

## 별도 표현 6문항 실측

Windows에서 위의 별도 표현 평가 명령을 실행한 결과입니다. BGE-M3와 BGE Reranker v2 M3를 사용했으며, 실행 당시 커밋 해시는 출력에 없어 확인되지 않았습니다.

| 방식 | Hit@3 | MRR@3 | 평균 Recall@3 |
| --- | ---: | ---: | ---: |
| BM25 | 3/6 (50.0%) | 0.417 | 0.500 |
| BGE 하이브리드 | 3/6 (50.0%) | 0.500 | 0.500 |
| BGE 하이브리드 + 리랭킹 | 2/6 (33.3%) | 0.250 | 0.333 |

| 문항 | BM25 | 하이브리드 | 리랭킹 |
| --- | ---: | ---: | ---: |
| `probe-other-deposits-a` | — | — | — |
| `probe-other-deposits-b` | — | — | — |
| `probe-move-before-refund-a` | — | — | — |
| `probe-move-before-refund-b` | 1 | 1 | 2 |
| `probe-new-tenant-a` | 1 | 1 | 1 |
| `probe-new-tenant-b` | 2 | 1 | — |

숫자는 첫 기대 출처의 순위이고, —는 상위 3개 안에 기대 출처가 없다는 뜻입니다. 하이브리드는 기존 적중 3건을 모두 1위에 올렸습니다. 리랭킹에서는 한 건이 상위 3개 밖으로 밀렸습니다. 이 표는 별도 표현 6문항의 검색 성능입니다.

## 개발용 10문항 실측

Windows에서 위의 개발용 평가 명령을 실행했습니다. 실행 당시 커밋 해시는 출력에 없어 확인되지 않았습니다.

| 방식 | Hit@3 | MRR@3 | 평균 Recall@3 |
| --- | ---: | ---: | ---: |
| BM25 | 10/10 | 0.950 | 1.000 |
| BGE 하이브리드 | 10/10 | 0.950 | 0.950 |
| BGE 하이브리드 + 리랭킹 | 6/10 | 0.533 | 0.600 |

| 문항 | BM25 | 하이브리드 | 리랭킹 |
| --- | ---: | ---: | ---: |
| `other-deposits` | 1 | 1 | — |
| `landlord-disclosure` | 1 | 1 | 1 |
| `move-before-refund` | 1 | 1 | — |
| `renewal-right` | 1 | 1 | — |
| `victim-eligibility` | 2 | 1 | 1 |
| `new-tenant-condition` | 1 | 2 | 3 |
| `remaining-in-home` | 1 | 1 | 1 |
| `silent-renewal` | 1 | 1 | — |
| `deposit-increase` | 1 | 1 | 1 |
| `late-registration` | 1 | 1 | 1 |

하이브리드는 전세사기 피해자 인정 요건의 기대 출처를 2위에서 1위로 올렸고, 새 임차인 조건 문항의 기대 출처는 1위에서 2위로 내려갔습니다. 다른 세대 보증금 문항에서는 BM25가 기대 출처 2개를 모두 찾았고 하이브리드는 1개를 찾았습니다. 리랭킹은 4문항에서 기대 출처를 상위 3개에 올리지 못했습니다. 개발용과 별도 표현 평가 모두에서 리랭킹의 Hit@3이 가장 낮았습니다.

- [BGE-M3 모델](https://huggingface.co/BAAI/bge-m3)
- [BGE Reranker v2 M3 모델](https://huggingface.co/BAAI/bge-reranker-v2-m3)
