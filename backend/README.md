# 서비스 서버

인증, 업로드·분석 요청 API, 결과 저장과 분석 이력, 알림 일정 및 등기부 버전 비교(재확인)를 담당합니다. 법령·판례 수집 연동도 이 역할에 포함됩니다.

## 구조

```
backend/
├── app/
│   ├── main.py          # FastAPI 앱 생성, CORS, 라우터 등록
│   ├── core/config.py   # 환경변수 설정 (저장소 루트 .env)
│   ├── collectors/      # 지식베이스 수집 (laws.py: 법령 조문, qna.py: 백문백답, precedents.py: 대법원 판례)
│   ├── services/        # 분석 실행(analysis_engine.py)과 결과 저장(analysis_store.py)
│   ├── clients/         # 외부 API 클라이언트
│   │   ├── law.py           # 국가법령정보 공동활용
│   │   └── public_data.py   # 공공데이터포털 (API 등록 목록 포함)
│   └── api/
│       ├── router.py    # 라우터 모음
│       ├── deps.py      # 클라이언트 주입
│       └── routes/      # 기능별 API (health.py, external.py, ...)
├── tests/               # 서버 단위 테스트
├── requirements.txt
└── requirements-dev.txt # 테스트 도구 포함
```

새 API는 `app/api/routes/`에 파일을 추가하고 `app/api/router.py`에 등록합니다.

## 실행

Python 3.11 이상이 필요합니다. 아래 명령은 `backend/` 폴더에서 실행합니다. `requirements.txt`에 `document/` 분석 모듈이 쓰는 패키지도 들어 있습니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example ../.env   # 처음 한 번, 값은 로컬에서만 채움
uvicorn app.main:app --reload
```

- 헬스체크: http://localhost:8000/api/health
- API 문서(Swagger): http://localhost:8000/docs

## Gemini 공개 근거 선택

시연 서버의 저장소 루트 `.env`에 `GEMINI_API_KEY`와 해당 키의 프로젝트에서 `generateContent`를 지원하는 `GEMINI_MODEL` ID를 설정하고 서버를 재시작합니다. 기존 `LLM_API_KEY`를 이미 설정했다면 키 이름은 그대로 둘 수 있습니다. `GEMINI_TIMEOUT`은 선택 설정이며 기본 5초입니다.

Gemini에는 신탁등기 카드의 공개 근거 ID·제목·요약만 보냅니다. 모델이 목록 안의 ID를 반환하면 해당 공개 근거를 먼저 표시합니다. 키나 모델이 빠져 있거나 호출에 실패하면 기존 근거 순서를 사용합니다.

### 리허설 모델 실제 호출 확인

`backend/`에서 `python -m app.services.check_gemini --model gemini-3.5-flash-lite`를 실행합니다. 명령은 가상 신탁등기 신호와 공개 근거만 사용합니다. JSON의 `passed`, `finish_reason`, `model`, `accepted_public_ids`를 공유하면 됩니다. `order_changed`가 false여도 모델이 기존 첫 출처를 골라 결과가 확인됐으면 통과할 수 있습니다. 후보 ID의 적용, 정상 종료 여부는 별도로 확인합니다.

`gemini-3.5-flash-lite`는 확인할 첫 후보입니다. 시연 프로젝트에서 `passed=true`로 확인한 ID를 `GEMINI_MODEL`에 설정합니다. 호출에 실패하면 HTTP 상태와 종료 이유로 권한·한도·모델 설정을 확인합니다. 출력에 키나 API 응답 원문은 포함되지 않습니다.

## 로그인

아이디·비밀번호로 가입하고, 로그인하면 받는 토큰을 모든 분석 API에 `Authorization: Bearer <토큰>` 헤더로 보냅니다. 분석 이력과 재확인은 본인 분석만 볼 수 있습니다.

| API | 하는 일 |
| --- | --- |
| `POST /api/auth/signup` | 가입 후 바로 로그인. JSON `{username, password}` → 201 `{user, token}` |
| `POST /api/auth/login` | 로그인. JSON `{username, password}` → `{user, token}` |
| `POST /api/auth/logout` | 지금 토큰만 끝냄 → 204 |
| `GET /api/auth/me` | 토큰의 사용자 `{user_id, username, created_at}` |

- 아이디는 영문·숫자·밑줄 3~20자, 비밀번호는 8~64자입니다. 어기면 422, 이미 있는 아이디면 409입니다.
- 로그인 실패는 아이디가 없을 때와 비밀번호가 틀릴 때 모두 401 "아이디 또는 비밀번호가 맞지 않아요."로 같게 답합니다.
- 토큰이 없거나 만료·로그아웃됐으면 분석 API를 포함해 401입니다. 화면은 401을 받으면 로그인 화면으로 보내면 됩니다.
- 남의 분석 id로 조회·재확인하면 403이 아니라 404입니다. 그런 분석이 있는지도 알 수 없게 하려는 것입니다.
- 저장: 분석과 같은 SQLite 파일에 `users`, `sessions` 표를 둡니다. 비밀번호는 표준 라이브러리 scrypt 해시만, 토큰은 SHA-256 해시만 저장합니다. 토큰 유지 기간은 `.env`의 `SESSION_DAYS`(기본 7일)입니다.
- 로그인 기능 전에 저장된 분석은 사용자가 없어 누구의 이력에도 나오지 않습니다.
- 비밀번호 찾기, 이메일 인증, 로그인 시도 횟수 제한은 없습니다.

## 분석 요청 API

모든 분석 API는 로그인이 필요합니다(위 [로그인](#로그인)).

업로드한 등기부·계약서와 입력값으로 `document/` 모듈을 순서대로 돌려 [분석 결과 형식](../docs/analysis-result.md) 하나를 만들고 저장합니다.

| API | 하는 일 |
| --- | --- |
| `POST /api/analyses` | 분석 실행 후 결과 저장 (multipart/form-data) |
| `POST /api/analyses/{analysis_id}/recheck` | 새로 뗀 등기부로 다시 분석하고 처음 결과와 비교 (아래 [등기부 재확인](#등기부-재확인)) |
| `GET /api/analyses/{analysis_id}` | 내 분석 결과 조회. 재확인 결과면 `recheck_of`, `comparison`도 있음 |
| `GET /api/analyses` | 내 최근 분석 목록 (id, 시각, 등급, 주소, `recheck_of`) |

`POST /api/analyses` 입력:

| 필드 | 필수 | 설명 |
| --- | --- | --- |
| `address` | O | 주소. 동·호까지 쓰면 등기부 호수와 비교함 |
| `property_type` | O | `아파트`, `오피스텔`, `연립다세대` |
| `deposit` | O | 보증금(원) |
| `area_m2` |  | 전용면적(㎡). 없으면 등기부 전용면적을 씀 |
| `dong_nm`, `ho_nm` |  | 주소에 동·호가 없을 때 |
| `other_tenant_deposits` |  | 다른 세대 보증금 합계(원, 0 이상). 다가구 등 집합건물이 아니면 등기부에 다른 세입자 보증금이 안 나와서, 이 값이 없으면 등급이 `판단보류`. 확정일자 부여현황·전입세대 열람으로 확인한 값을 넣으면 선순위에 더해 계산함. 다른 세대가 없으면 `0`. 다른 세대 확인 신호(`HIDDEN_SENIOR_CLAIM_CHECK_NEEDED`)가 없는 집합건물에는 반영하지 않고 `notes`에 안내함 |
| `registry_file` |  | 등기사항전부증명서 PDF, 스캔본 또는 사진. 여러 장 가능(쪽 순서대로) |
| `contract_files` |  | 계약서 PDF 또는 사진. 여러 장 가능(쪽 순서대로) |

파일은 PDF, JPG, PNG, WEBP만 받습니다. 아이폰 HEIC 사진은 OCR 모듈이 열지 못해서 415로 거절하고 JPG로 바꿔 올리라고 안내합니다. 사진·스캔본은 RapidOCR로 읽고, 처음 실행할 때 모델(약 20MB)을 내려받습니다.

처리 순서는 주소 → 등기부(입력한 주택 유형을 함께 넘김) → 시세(등기부의 선순위 금액과 전용면적 사용) → 특약 → 위험 등급(다른 세대 보증금 반영) → AI 리포트 카드입니다. 빠진 입력이나 실패한 단계는 결과의 `data_status`에 남고, 왜 건너뛰었는지는 응답의 `notes`에 적습니다.

응답은 `{analysis_id, created_at, input, result, notes}`입니다. `input`은 입력 요약(파일은 `registry_pages`·`contract_pages` 장수만), `result`는 [분석 결과 형식](../docs/analysis-result.md)이고 아래 칸이 붙습니다.

- `report_cards`: 위험 신호마다 설명·할 일·공개 근거 ([ai/report_cards.py](../ai/README.md)). 저장 전에 붙여서 조회해도 같습니다.
- `clause_review`: 계약서 특약의 담보권 제한 문구 검토 ([ai/clause_review.py](../ai/README.md)). 계약서를 올렸을 때만 있습니다. 등급에는 반영하지 않습니다.

- 원본 파일은 저장하지 않고, 입력 요약과 결과만 `backend/var/analyses.db`(SQLite)에 저장합니다. 재확인 분석은 같은 표에 처음 분석 id(`recheck_of`)와 비교 결과를 함께 저장합니다. 분석마다 요청한 사용자(`user_id`)도 저장합니다. DB가 정해지면 `analysis_store.py`만 바꿉니다.
- 주소는 `JUSO_API_KEY`, 시세는 국토교통부 실거래가·건축물대장 API를 활용신청한 `PUBLIC_DATA_API_KEY`가 있어야 합니다. 없으면 해당 부분이 `API_UNAVAILABLE`로 실패하고 등급은 `판단보류`가 됩니다.
- 실거래가·건축물대장 응답은 `document/api_cache`가 SQLite에 저장해 두고 다시 씁니다. API가 실패하면 만료된 저장본을 쓰고 결과의 `data_source`·`data_saved_at`에 표시합니다. `.env`의 `PUBLIC_API_CACHE=off`로 끄고, `PUBLIC_API_CACHE_PATH`로 위치를 바꿉니다(기본 `data/local/public_api_cache.sqlite`). 자세한 내용은 [document/api_cache](../document/api_cache/README.md)를 참고하세요.

### 등기부 재확인

잔금 직전 등에 등기부를 새로 떼어 처음 분석과 비교합니다. 계약 뒤에 근저당·가압류가 새로 생기거나 선순위가 늘었는지 알려 줍니다. 등기부 원본이나 권리 목록은 따로 저장하지 않고, 이미 저장된 두 분석 결과(등급, 선순위 요약, 위험 신호, 소유권이전 건수·날짜)만 비교합니다.

`POST /api/analyses/{analysis_id}/recheck` (multipart/form-data)

| 필드 | 필수 | 설명 |
| --- | --- | --- |
| `registry_file` | O | 새로 발급한 등기부 PDF, 스캔본 또는 사진. 여러 장 가능 |
| `contract_files` |  | 계약서도 다시 보려면 함께 올림. 없으면 특약은 다시 분석하지 않고 `notes`에 안내 |

- 주소, 주택 유형, 보증금, 면적, 다른 세대 보증금은 처음 분석의 입력값을 그대로 씁니다.
- 결과는 새 분석으로 저장되고(`recheck_of` = 처음 분석 id), 처음 분석은 바뀌지 않습니다.
- 응답에는 평소 응답에 더해 `recheck_of`와 `comparison`이 붙습니다.

| `comparison` 칸 | 설명 |
| --- | --- |
| `status` | `compared`, `no_baseline`(처음 분석에 읽은 등기부가 없음), `failed`(새 등기부를 못 읽음), `address_mismatch`(새 등기부 주소가 입력 주소와 달라 다른 집일 수 있음. 비교하지 않음) |
| `changed` | 등급·선순위 합계·종류별 건수·위험 신호·소유자 중 바뀐 것이 있는지 |
| `alert` | 선순위 합계나 건수가 늘었거나, 위험·주의 신호가 새로 생기거나 건수가 늘었거나, 소유자가 바뀌었거나, 등급이 나빠졌는지 |
| `grade`, `senior_amount_total`, `senior_burden_ratio` | 처음과 지금 값 (`before`, `after`) |
| `senior_counts_changed` | 바뀐 종류별 건수. 예: `{"mortgage": {"before": 1, "after": 2}}` |
| `flags_added`, `flags_removed` | 새로 생긴 신호, 사라진 신호 (`code`, `level`, `title`) |
| `flags_increased` | 양쪽에 있지만 건수(`value`)가 늘어난 등기부 신호. 예: 가압류 1건 → 2건 (`before`, `after`) |
| `ownership` | `ownership_transfer_count`(소유권이전 건수), `last_ownership_date`(마지막 소유권 접수일)의 `before`·`after`와 `changed`. 이름은 쓰지 않음. 이 기능 전에 한 분석은 `before`가 `null`이고 `changed`는 `false`이며, `summary`에 "소유자 변경은 확인하지 못했어요" 안내가 붙음 |
| `summary` | 화면에 그대로 보여 줄 문장 목록 |

## 외부 API 키 등록

저장소 루트의 `.env`에 넣습니다. 형식은 [.env.example](../.env.example)을 참고하세요.

| 변수 | 값 |
| --- | --- |
| `LAW_API_OC` | 국가법령정보 공동활용(open.law.go.kr) 신청 시 등록한 이메일의 `@` 앞부분 |
| `PUBLIC_DATA_API_KEY` | 공공데이터포털 마이페이지의 일반 인증키 중 **Decoding** 키. 분석에는 국토교통부 아파트·오피스텔·연립다세대 매매 실거래가와 건축HUB 건축물대장정보를 활용신청해야 함 |
| `JUSO_API_KEY` | 도로명주소 개발자센터(business.juso.go.kr)의 검색 API 승인키 |

서버를 켜고 http://localhost:8000/docs 에서 확인합니다.

- `GET /api/external/status`: 키가 들어갔는지(값은 표시하지 않음)와 등록된 공공데이터 API 목록
- `GET /api/external/law/search?query=주택임대차보호법`: 법령 검색 (`target=prec`이면 판례)
- `GET /api/external/law/{ID}`: 법령·판례 본문
- `GET /api/external/public-data/{이름}?...`: 등록된 공공데이터 API 호출 (쿼리 파라미터는 그대로 전달)

### 공공데이터 API 추가

실거래가·건축물대장은 `document/price`가 직접 호출하므로 등록하지 않습니다. 그 밖에 서버에서 부를 API는 [public_data.py](app/clients/public_data.py)의 `PUBLIC_DATA_APIS`에 이름과 요청 경로를 추가합니다. 경로는 API 상세 페이지의 요청주소에서 `https://apis.data.go.kr` 뒤 부분입니다. `serviceKey`는 자동으로 붙습니다.

```python
"qna": PublicDataApi(path="/기관코드/서비스명/오퍼레이션", description="설명"),
```

코드에서는 `await client.call("qna", pageNo=1)`처럼 호출합니다.

## 지식베이스 수집

법령 조문, 백문백답, 대법원 판례를 모아 `data/knowledge_base/`에 저장합니다. 형식과 대상은 [지식베이스 README](../data/knowledge_base/README.md)를 참고하세요.

```bash
python -m app.collectors.laws   # 법령 조문 (LAW_API_OC 필요)
python -m app.collectors.qna    # 백문백답 (PUBLIC_DATA_API_KEY 필요)
python -m app.collectors.precedents  # 대법원 판례 (LAW_API_OC 필요)
```

## 테스트

```bash
pytest
```

## 분석 요청의 RAG 검색

`RAG_SEARCH_MODE`는 `bm25`(기본), `hybrid`, `rerank` 중 하나를 설정합니다. 하이브리드 모드는 [로컬 BGE 모델을 먼저 준비](../ai/hybrid-search.md)한 환경에서 사용합니다. 서버는 자료군별 임베딩을 최초 사용 시 메모리에 만들고 이후 요청에서 재사용합니다. 모델이 준비되지 않았거나 벡터 검색에 실패하면 BM25로 처리합니다.

등기부 재확인, 소유권 제한, 선순위 부담률, 임차권등기, 다가구 보증금, 반환 유예, 신탁등기 및 담보권 제한 예시는 공개 검색어로만 조회합니다. 법령·백문백답에 더해 국가법령정보센터 판례, HUG 피해 유형 사례, 법무부 표준계약서의 검토된 요약을 사용합니다.

Gemini 응답은 공개 근거 ID와 검토용 예시 ID로 검증합니다. 화면에는 승인한 자료의 설명과 표준계약서 예시를 조합해 표시합니다. 반환 유예에는 원본 확인 안내와 근거만 표시합니다.

## 서버 등기부 재확인 이메일

`.env`에 `REMINDER_SMTP_HOST`, `REMINDER_SENDER`, `REMINDER_RECIPIENT`와 SMTP 제공자가 요구하는 포트·보안 방식·인증값을 설정한 뒤 API를 재시작합니다. 예약 조회·변경·취소는 로그인한 본인의 분석에서만 가능합니다. 발송은 시연용이며, 모든 계정의 알림은 서버에 설정된 `REMINDER_RECIPIENT` 한 곳으로 보냅니다. 사용자별 이메일 수신함은 지원하지 않습니다. 이메일에는 계약서·주소·보증금이 들어가지 않습니다.

리포트의 등기부 재확인 화면에서 잔금 예정 시각을 등록하면 30분 전에 보내고, 종료일을 함께 입력하면 잔금 이후 30일마다 추가로 알려 줍니다. 새 등기부는 사용자가 업로드합니다. 대기 일정은 수정하거나 취소할 수 있고, 설정이 비어 있으면 기존 캘린더 파일을 이용합니다.

일정은 분석 이력과 같은 SQLite 파일에 저장됩니다. 서버는 15초 간격으로 확인하고, 일시적 발송 실패는 5분 뒤 재시도합니다. 이미 잔금 시각이 지났거나 정기 일정의 발송 범위를 지났으면 건너뜁니다. SMTP가 수락한 직후 DB 기록 전에 프로세스가 종료되면 재발송될 수 있습니다.
