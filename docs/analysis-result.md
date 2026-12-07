# 분석 결과 형식 초안

업로드를 처리하는 서비스 서버와 분석 엔진이 주고받을 형식을 논의하기 위한 문서입니다. 예시는 모두 가상 데이터입니다.

## 역할

- 문서 분석 엔진(document/)은 숫자 계산과 위험 신호 판정을 합니다. 등급(`grade`), 항목별 신호(`flags`), 가격 카드, 특약 구역 텍스트를 만듭니다.
- AI 모듈(ai/)은 특약 구역 텍스트에서 특약 후보 문장을 고르고 의미·누락 여부를 검토하며, 각 신호에 검색 근거와 설명을 붙입니다.
- 서비스 서버(backend/)는 결과 조회 API를 제공하고, 프론트엔드는 이 형식에 맞춰 표시합니다.
- 첫 시연 화면에는 총점을 넣지 않고 등급과 신호 목록을 먼저 보여줍니다.

## 공통 규칙

- 금액은 원 단위 정수입니다.
- 비율은 0-1 소수이며, 계산에 필요한 값이 없으면 `null`입니다.
- 필드 이름은 snake_case입니다.
- 주소 키는 `"법정동코드(10자리)-본번(4자리)-부번(4자리)"` 문자열입니다.

## 예시

- [정상 분석](examples/analysis-result-ok.json)
- [시세·특약 추출 실패](examples/analysis-result-failed.json)

## 필드

| 필드 | 설명 |
| --- | --- |
| `grade` | 전체 등급. `안전`, `주의`, `위험`, `판단보류` |
| `data_status.overall` | `complete` 또는 `incomplete` (하나라도 실패하면 incomplete) |
| `data_status.items[]` | 부분별 상태. `part`는 `price`, `registry`, `special_terms`, `status`는 `ok`, `failed`, `not_provided` |
| `data_status.items[].reason_code` | 실패 코드. `ADDRESS_NOT_FOUND`, `NO_TRADES`, `API_UNAVAILABLE`, `PARSE_FAILED` |
| `data_status.items[].reason` | 화면에 보여 줄 실패 이유 문장. `price`가 `API_UNAVAILABLE`이면 `"실거래가 서비스에 잠시 연결하지 못했어요. 잠시 후 다시 시도해 주세요."`처럼 원문 오류 코드 없이 씀. 모든 모듈이 해요체로, 전문 용어는 풀어서 "무엇이 안 됐는지 + 무엇을 하면 되는지"를 씀 |
| `data_status.items[].reason_detail` | `price` 실거래가 조회 실패(`API_UNAVAILABLE`, `PARSE_FAILED`)일 때만. 원문 오류(예: `API 오류 [04] HTTP_ERROR / HTTP 에러`). 로그·디버그용이라 화면에 쓰지 않음. 주소 변환 실패(`API_UNAVAILABLE`, `PARSE_FAILED`, 검색어 오류)로 시세를 못 구했을 때는 이 칸이 없고, `reason`은 "주소 확인 서비스에 일시적으로 연결하지 못했어요. 잠시 후 다시 시도해 주세요."처럼 원문 오류 없이 씀. 주소 API 원문 오류는 서버 로그에만 남김 |
| `data_status.items[].data_source` | `price` 항목만. 공공 API(실거래가·건축물대장) 응답을 어디서 받았는지. `api`(새로 조회, 일부만 캐시여도 api), `cache`(모두 만료 전 캐시), `stale_cache`(API가 실패해 만료된 저장본 사용), API를 부르지 않았으면 `null`. `stale_cache`이고 `status`가 `ok`이면 `reason`에 저장 시각 안내 문장이 들어갑니다. 화면 안내는 `stale_cache`일 때만 띄웁니다 (`cache`는 만료 전이라 사실상 최신). 만료 후 30일이 넘은 저장본은 쓰지 않고 `failed`(`API_UNAVAILABLE`)가 됩니다 |
| `data_status.items[].data_saved_at` | `price` 항목만. `cache`·`stale_cache`일 때 사용한 캐시 데이터의 저장 시각(여러 건이면 가장 오래된 것). ISO 8601, `+09:00` (예: `"2026-11-20T14:30:00+09:00"`). `api`·`null`이면 `null`. 화면 날짜 표시는 `reason` 문장 대신 이 값을 씁니다 |
| `property.housing_type` | 주택 유형. `아파트`, `오피스텔`, `연립다세대` |
| `price_card.deposit` | 보증금 |
| `price_card.senior_amount_used` | 선순위 계산에 실제 사용한 금액 (근저당은 채권최고액) |
| `price_card.estimated_price` | 추정 시세. 못 구하면 `null` |
| `price_card.sample_count` | 시세 산정에 쓴 거래 건수 |
| `price_card.method`, `method_label` | 시세 산정 방식 코드와 설명 |
| `price_card.base_date`, `trade_period` | 시세 기준일과 조회한 거래 기간 |
| `price_card.confidence` | 시세 신뢰도. `높음`, `중간`, `낮음` |
| `price_card.jeonse_ratio` | 보증금 / 시세 |
| `price_card.senior_burden_ratio` | (선순위 금액 + 보증금) / 시세 |
| `price_card.other_tenant_deposits` | 다가구 등에서 사용자가 입력한 다른 세대 보증금 합계. 다른 세대 확인 신호(`HIDDEN_SENIOR_CLAIM_CHECK_NEEDED`)가 있을 때만 `senior_amount_used`에 더해짐. 안 넣었거나 신호가 없어 반영하지 않으면 `null` |
| `price_card.confidence_label` | 시세 신뢰도가 `낮음`이면 `"추정 시세 기준 · 신뢰도 낮음"`, 아니면 `null`. 가격 카드에 그대로 표시 |
| `registry_summary` | 선순위 합계 카드용 요약. 등기부를 못 읽었거나 안 냈으면 `null` |
| `registry_summary.senior_amount_total` | 읽은 선순위 금액 합계 |
| `registry_summary.senior_counts` | 종류별 건수. `mortgage`(근저당), `hypothec`(저당권), `jeonse_right`(전세권), `lease_right`(임차권) |
| `registry_summary.summary_label` | 한 줄 요약. 예: `"근저당 2건 · 전세권 1건"`, 없으면 `"선순위 등기 없음"` |
| `registry_summary.senior_amount_missing_count` | 금액을 못 읽은 선순위 등기 건수. 1 이상이면 화면에 따로 표시 |
| `registry_summary.ownership_transfer_count` | 말소되지 않은 소유권이전 등기 건수. 등기부 재확인에서 소유자가 바뀌었는지 비교할 때 씀 (이름은 넣지 않음) |
| `registry_summary.last_ownership_date` | 가장 최근 소유권보존·이전 접수일 (`YYYY-MM-DD`). 없으면 `null` |
| `flags[]` | 신호 하나당 객체 하나. `code`, `level`(`안전`, `주의`, `위험`, `확인필요`), `value`, `threshold`, `source`, `message` |
| `flags[].message` | 화면 신호 카드 제목 밑에 보여 줄 쉬운 한 문장(해요체). 왜 위험한지를 전문 용어 없이 쓰고 `value`가 있으면 숫자를 넣음. 예: `"보증금이 추정 시세의 83%라서, 집이 경매로 넘어가면 보증금을 다 돌려받지 못할 수 있어요."` 할 일은 넣지 않음(화면 문구표·`report_cards.actions`에 있음). `source`는 근거라 '더 보기'로 보냄. 위험 등급 모듈(`document/risk/messages.py`)이 마지막에 붙이며 등급에는 영향 없음. 문장표에 없는 새 코드는 `null` |
| `special_terms.extraction_status` | 특약 구역 추출 상태. `ok`, `failed`. 실패하면 AI는 누락 대신 판단 보류로 처리 |
| `special_terms.section_text` | 마스킹을 마친 특약 구역 텍스트. 실패하면 `null` |
| `special_terms.masked` | 개인정보(주민번호·전화·계좌·전자우편·당사자 이름) 마스킹 처리를 했는지. 개인정보가 하나도 없다는 보장은 아님 |
| `special_terms.external_send_allowed` | 특약 텍스트를 외부 LLM에 보내도 되는지. 실제 계약서는 기본 `false`이고, 시연용 가상 계약서(`is_demo_data`)이면서 상세 주소를 가린 뒤 주소나 이름으로 보이는 글자가 없을 때만 `true`. AI 모듈은 `masked`가 아니라 이 값을 보고, 보낼 텍스트는 `document.contract.external_llm_terms()`로 받음(상세 주소를 가린 텍스트). `section_text`의 주소는 가리지 않음 |
| `special_terms.masking` | `counts`(종류별로 가린 개수), `residual_risks`(남은 위험: `ADDRESS`, `POSSIBLE_NAME`), `external_address_masked`(외부로 보낼 때 가리는 상세 주소 개수), `is_demo_data`, `external_send_blocked_by`(`REAL_DOCUMENT`, `RESIDUAL_RISK`, 허용이면 `null`). 성공일 때만 |
| `special_terms.page` | 특약 칸이 시작하는 쪽 |
| `special_terms.form` | `standard_2023`(2023.10 개정 표준계약서 기본특약 확인) 또는 `unknown`. 성공일 때만 |
| `special_terms.base_terms[]` | 양식에 인쇄된 기본특약 ①-⑥. `no`, `text`, `note`, `choice`(체크박스 선택), `choice_status`(`selected`, `none_selected`, `unreadable`, `not_applicable`). 사진·스캔으로 읽으면 체크박스는 항상 `unreadable`. 성공일 때만 |
| `special_terms.check_items[]` | 원본에서 확인할 항목. ④ 분쟁조정 동의, ⑤ 철거·재건축 계획, ⑥ 상세주소 부여 신청 동의. `no`, `topic`, `choice`, `choice_status`(위 값 또는 `not_found`), `message`(화면에 그대로 보여 줄 안내). 위험 신호·등급에는 쓰지 않으므로 화면에서는 경고가 아니라 "원본에서 확인할 항목" 안내로 표시. 표준계약서가 아니면 빈 목록. 특약 추출에 실패하면 필드 없음 |
| `special_terms.custom_terms[]` | `※ 기타` 아래 당사자가 직접 쓴 특약. `no`(번호), `text`(번호를 뺀 본문. 화면에서 번호는 `no`로 붙임). AI 모듈의 특약 검토 대상. 성공일 때만 |
| `special_terms.custom_terms_text` | 직접 쓴 특약만 이은 텍스트. 줄마다 `"1. 본문"` 모양. 없으면 `null`. 성공일 때만 |
| `special_terms.section_status` | 구역별 상태. `base_terms`(기본특약 ①-⑥), `custom_terms`(※ 기타). 값은 `read`(읽음), `empty`(비어 있음), `failed`(추출 실패). 추출에 실패하면 둘 다 `failed` |
| `special_terms.warnings[]` | `CUSTOM_MARKER_NOT_FOUND`, `BASE_TERMS_INCOMPLETE`, `NO_CUSTOM_TERMS`, `LOW_OCR_CONFIDENCE`, `END_MARKER_NOT_FOUND`. 자세한 뜻은 [document/contract](../document/contract/README.md). 성공일 때만 |

## 등급 정하는 방법 (팀 합의 2026-11-27)

- 주의 구간은 70/80입니다. 전세가율·선순위 부담률이 70% 이상이면 주의, 80% 초과면 위험입니다.
- 전세가율 `JEONSE_RATIO_HIGH`의 `source`는 "(70%는 서울시 「전세 사기 예방 A to Z」, 80% 초과 위험은 서울시 '내 손안에 서울' 안내)"로 끝납니다. 70%는 서울시 청년 안내서 「전세 사기 예방 A to Z」(전자책 11쪽 "전세가율이 70%를 넘지 않는 것이 안전한 보증금 수준"), 80% 초과 위험은 서울시 '내 손안에 서울' 2023.05.17 "80% 초과 시 위험"이 근거입니다. 주의 경계만 70%가 아니면 "(N% 이상 주의는 팀 기준, 80% 초과 위험은 서울시 안내)", 위험 경계를 80%가 아닌 값으로 바꾸면 "(팀 기준)"으로 돌아갑니다.
- 공식 수치가 없는 기준은 `source`에 팀 기준이라고 적습니다. 등기부 열람 7일 `REGISTRY_OUTDATED`는 "(분석일 기준 경과 일수, 7일은 팀 기준)", 신축 `NO_BUILDING_TRADES`는 "(같은 건물 거래 건수, 준공 3년 이내. 3년은 팀 기준)"입니다. 신축 부풀림 의심 문구에도 "3년과 30%는 … 팀 기준"이라고 적습니다.
- 선순위 부담률 `SENIOR_BURDEN_HIGH`의 `source`는 "(70%·80%는 HUG 반환보증 보증료 구간 경계)"로 끝납니다. HUG 부채비율 보증료 구간은 70% 이하 / 80% 이하 / 80% 초과입니다. 위험 경고 기준이 아니라 보증료 구간이라는 단서는 화면 카드에 넣지 않고 [리스크 규칙표](risk-rules.md)에만 둡니다. (팀 합의 2026-12-02)
- 신축 부풀림 의심 `PRICE_INFLATION_SUSPECTED`는 `확인필요`입니다(등급 영향 없음). `source`는 "주변 시세보다 높아요. 감정평가나 주변 시세를 확인하세요."로 시작하고, 30%는 안내를 띄우는 팀 기준이라고 적습니다. (팀 합의 2026-12-02)
- 입력 주소와 등기부 주소가 다르면 `판단보류`입니다.
- `위험` 신호가 하나라도 있으면 `위험`입니다.
- 시세를 못 구했거나, 등기부를 못 읽었거나, 선순위 금액을 모르면 `판단보류`입니다.
- 등기부를 스캔본·사진(OCR)으로 읽었을 때 취소선만 있고 말소 등기가 없는 등기는 살아 있는 것으로 계산하고 `STRIKE_WITHOUT_CANCEL_ENTRY`(확인필요)를 띄웁니다.
- 다가구 등 집합건물이 아니면 `HIDDEN_SENIOR_CLAIM_CHECK_NEEDED`("다른 세대의 선순위 보증금 확인 필요")를 띄웁니다. 다른 세대 보증금 합계(`other_tenant_deposits`)를 모르면 `판단보류`이고, 입력하면 선순위에 더해 계산합니다. 아파트·다세대처럼 신호가 없으면 다른 세대 보증금은 이 집의 선순위가 아니라서 입력해도 더하지 않습니다.
- 등기부 사진에 표제부가 없어 입력한 주택 유형(아파트·오피스텔·연립다세대)으로 집합건물로 계산했으면 `TITLE_SECTION_CHECK_NEEDED`("등기부 표제부 확인 필요", 확인필요)를 띄웁니다. 표제부가 나온 쪽도 올리라고 안내합니다. `source`는 연립다세대면 다가구 여부(다른 세대 보증금), 아파트·오피스텔이면 대지권 등 표제부 내용을 확인하라는 문구입니다. 등급에는 반영하지 않습니다.
- 시세 신뢰도가 `낮음`이면 가격 신호만 `주의`까지 낮추고, 가격 카드에 `confidence_label`을 붙입니다. 단, 비율이 100% 이상이면 신뢰도와 관계없이 `위험`입니다.
- 비율 구간 판정은 반올림 전 금액(보증금, 선순위, 시세)으로 합니다. `price_card`의 비율과 신호 `value`는 소수 넷째 자리로 반올림한 표시값이라, 예를 들어 0.80001은 0.8로 보이지만 80% 초과라 `위험`입니다.
- 임차할 호실이 근린생활시설 등 비주거로 확인되면 `NON_RESIDENTIAL`(주의)을 띄우고 등급은 최소 `주의`입니다. 시세·등기부·선순위가 빠져도 `판단보류`로 두지 않습니다(이미 `위험`이면 그대로, 주소 불일치면 `판단보류`). `source`는 "HUG 전세보증금반환보증 대상에서 제외되는 용도예요 (근린생활시설 등 주거용이 아님)."로 시작합니다. 근거는 건축물대장 전유부 호 용도, 또는 일반건물 전체가 근린생활시설(건축물대장 주용도나 등기부 표제부 건물내역)입니다. (팀 합의 2026-12-02)
- 건물에 근린생활시설이 섞여 있는데 임차할 호실 용도를 확인하지 못했으면 `UNIT_PURPOSE_CHECK_NEEDED`("호실 용도 확인 필요", 확인필요)를 띄웁니다. 등급에는 반영하지 않습니다. 집합건물이면 건축물대장 전유부에서 계약할 호실 용도를 확인하라고 안내합니다. `NON_RESIDENTIAL`이 있거나 호실이 주거용으로 확인되면 띄우지 않습니다. (팀 합의 2026-12-02)
- 그 밖에는 `flags`에서 가장 높은 `level`이 등급입니다. `확인필요`는 등급에 반영하지 않습니다.

## 특약 표시 (팀 합의 2026-11-27)

- 특약 추출에 실패하면 특약 부분만 판단보류이고, 전체 등급은 바뀌지 않습니다.
- 대신 `flags`에 `SPECIAL_TERMS_CHECK_NEEDED`(확인필요, "특약 확인 필요")를 넣어 전체 요약에 보이게 합니다. 기본특약·직접 쓴 특약 중 어느 구역이든 `failed`이면 넣습니다.
- 어느 구역이든 `failed`이면 `data_status`의 `special_terms`도 `failed`(전체 `incomplete`)입니다. 읽은 구역의 텍스트는 그대로 넘기고, 어느 구역을 못 읽었는지는 `section_status`로 구분합니다.
- 화면에서 "특약 없음"은 `special_terms.section_status.custom_terms`가 `empty`일 때만 씁니다. `failed`는 "특약 없음"으로 보여 주지 않습니다.

## 담보권 제한·보증금 반환 특약 검토

담보권 제한 기간이 짧거나 확인한 특약에 해당 문구가 없으면 추가·수정 예시를 제공합니다. 보증금 반환을 미루거나 새 임차인과 연결하는 문구에도 수정 예시를 제공합니다. 관련 공개 근거가 없으면 원본 확인 안내를 표시합니다.

새 분석에 특약 추출 결과가 있으면 생성 및 상세 조회 응답의 `result.clause_review`에 다음 값이 들어갑니다. 기존 저장 결과와 특약 미제공 결과에는 필드가 없을 수 있습니다.

| 필드 | 의미 |
| --- | --- |
| `status` | `suggest_example` 검토용 문구 제공, `example_matched` 확인한 예시 문구와 일치, `review_required` 원본 확인 필요, `unreadable` 추출 실패 또는 신뢰도 낮음 |
| `description` | 화면에서 보여줄 검토 안내 |
| `suggestion` | 예시 제공 시 `label`, `notice`, `text`. 다른 경우 `null` |
| `evidence` | 예시 문구의 공개 출처 목록. 출처가 없으면 빈 배열 |

검토 결과는 전체 등급이나 기존 신호에 반영하지 않습니다. 추출한 원문을 검토 응답에 복사하거나 외부 모델로 보내지 않습니다.

### 등기부 전용면적

`property.registry_exclusive_area_m2`는 등기부에서 읽은 전용면적입니다. 등기부를 읽지 못했거나 면적이 없으면 `null`이며, 예전 저장 결과에서는 필드가 없을 수 있습니다. `property.exclusive_area_m2`는 시세 조회에 사용한 면적 등 기존 표시용 값을 유지합니다.
