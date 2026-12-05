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

별도 표현 6문항의 BM25 기준값은 Hit@3 3/6, MRR@3 0.417입니다. BGE 모델을 실제로 실행한 뒤 비교 결과와 실행 커밋을 기록합니다.

- [BGE-M3 모델](https://huggingface.co/BAAI/bge-m3)
- [BGE Reranker v2 M3 모델](https://huggingface.co/BAAI/bge-reranker-v2-m3)
