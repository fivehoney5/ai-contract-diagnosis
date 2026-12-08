// 서버가 보내는 코드값을 화면 문구로 바꾸는 표. 코드 뜻은 docs/risk-rules.md, document/*/README.md 기준.
import type { PartName } from '../types/analysis'

interface FlagText {
  title: string
  /**
   * 왜 위험한지 한 문장. 서버가 flags[].message(PR #69)를 보내면 그 문장을 쓰고,
   * message가 없는 예전 분석 결과에서만 이 문장을 쓴다
   */
  reason: string
  /** 신호가 떴을 때 사용자가 할 일 (이유는 reason에 두고 여기엔 할 일만) */
  action: string
  /** value가 비율이면 ratio, 건수면 count, 일수면 days */
  unit?: 'ratio' | 'count' | 'days'
}

export const FLAG_TEXT: Record<string, FlagText> = {
  JEONSE_RATIO_HIGH: {
    title: '보증금이 집값에 비해 높아요 (전세가율)',
    reason: '보증금이 집값에 비해 높아서, 집이 경매로 넘어가면 보증금을 다 돌려받지 못할 수 있어요.',
    action: '보증금을 낮추거나, 전세보증보험에 가입할 수 있는지 먼저 확인하세요.',
    unit: 'ratio',
  },
  SENIOR_BURDEN_HIGH: {
    title: '나보다 먼저 받아 갈 돈과 내 보증금을 합치면 집값에 가까워요 (선순위 부담률)',
    reason: '집이 경매로 넘어가면 보증금을 다 돌려받지 못할 수 있어요.',
    action: '근저당 말소나 보증금 조정을 요구하세요.',
    unit: 'ratio',
  },
  NO_BUILDING_TRADES: {
    title: '같은 건물 매매 거래가 없어 집값을 알기 어려워요',
    reason: '신축이라면 분양가·감정가가 부풀려졌을 수 있어요.',
    action: '주변 비슷한 집 시세와 비교해 보세요.',
    unit: 'count',
  },
  PRICE_INFLATION_SUSPECTED: {
    title: '이 집 거래 가격이 부풀려졌을 수 있어요',
    reason: '최근 거래가가 주변보다 높아요.',
    action: '여러 거래와 공시가격을 함께 비교하세요.',
  },
  OWNERSHIP_RESTRICTED: {
    title: '집이 묶여 있거나 경매가 시작된 기록이 있어요 (압류·가압류·가처분·경매개시결정)',
    reason: '말소되지 않은 권리 제한 등기가 있어요.',
    action: '해결되기 전에는 계약을 미루세요.',
    unit: 'count',
  },
  PROVISIONAL_REGISTRATION: {
    title: '다른 사람이 이 집 권리를 미리 잡아 둔 기록이 있어요 (가등기)',
    reason: '나중에 소유자가 바뀔 수 있어요.',
    action: '가등기가 말소되기 전에는 계약을 미루세요.',
    unit: 'count',
  },
  TRUST_REGISTERED: {
    title: '집 소유권이 신탁회사에 넘어가 있어요 (신탁등기)',
    reason: '집주인이 아니라 신탁회사가 소유자예요.',
    action: '신탁원부를 떼고 신탁회사의 동의서를 받으세요.',
    unit: 'count',
  },
  LEASE_RIGHT_REGISTERED: {
    title: '세입자가 보증금 권리를 등기해 둔 기록이 있어요 (임차권등기)',
    reason: '이전 세입자가 보증금을 돌려받지 못했다는 신호예요.',
    action: '계약을 다시 생각해 보세요.',
    unit: 'count',
  },
  JEONSE_RIGHT_EXISTS: {
    title: '다른 사람의 전세 권리가 등기부에 남아 있어요 (전세권)',
    reason: '다른 사람의 전세권이 남아 있어, 지우지 않으면 그 사람이 나보다 먼저 보증금을 돌려받는 순서가 돼요.',
    action: '이전 세입자의 전세권이면 잔금 전에 말소한다는 특약을 넣으세요.',
    unit: 'count',
  },
  SENIOR_AMOUNT_UNREADABLE: {
    title: '나보다 먼저 받아 갈 돈 중 금액을 읽지 못한 기록이 있어요',
    reason: '금액을 읽지 못해, 실제 빚이 계산보다 많을 수 있어요.',
    action: '등기부 을구의 채권최고액을 직접 확인해 주세요.',
    unit: 'count',
  },
  LAND_RIGHT_CHECK_NEEDED: {
    title: '건물 밑 땅에 대한 권리를 확인해야 해요 (대지권·별도등기)',
    reason: '땅에 대한 권리가 안 보이거나 땅에 따로 잡힌 빚이 있으면 경매 때 보증금을 덜 돌려받을 수 있어요.',
    action: '등기부 표제부의 대지권 표시와 토지 등기부를 확인하세요.',
  },
  STRIKE_WITHOUT_CANCEL_ENTRY: {
    title: '지워진 것처럼 보이지만 아직 남아 있을 수 있는 기록이 있어요',
    reason: '사진·스캔본에서 읽은 줄이라 살아 있는 등기로 계산했어요.',
    action: '등기부 원본에서 말소 여부를 확인하세요.',
    unit: 'count',
  },
  REGISTRY_OUTDATED: {
    title: '등기부를 뗀 지 오래됐어요',
    reason: '그사이 새 빚이나 압류가 생겼을 수 있어요.',
    action: '계약 직전과 잔금 직전에 등기부를 새로 떼어 다시 확인하세요.',
    unit: 'days',
  },
  REGISTRY_ADDRESS_MISMATCH: {
    title: '입력한 주소와 등기부 주소가 달라요',
    reason: '다른 집의 등기부일 수 있어요.',
    action: '지번과 호수가 맞는 등기부를 다시 올려 주세요.',
  },
  HIDDEN_SENIOR_CLAIM_CHECK_NEEDED: {
    title: '먼저 들어온 다른 세대 보증금을 확인해야 해요',
    reason:
      '다가구 등이거나 등기부 사진에 표제부가 없어 건물 유형을 확인하지 못하면, 다른 세대 보증금이 등기부에 나오지 않아요.',
    action: '표제부가 나온 쪽을 함께 올리거나 확정일자 부여현황과 전입세대 열람으로 확인하세요.',
  },
  TITLE_SECTION_CHECK_NEEDED: {
    title: '등기부 첫 부분(표제부)을 확인하지 못했어요',
    reason: '사진에 표제부가 없어 입력한 주택 유형으로 계산했어요.',
    action:
      '빌라라면 다가구 건물인지, 아파트·오피스텔이라면 대지권 등을 확인할 수 있게 표제부가 나온 쪽도 올려 주세요.',
  },
  VIOLATION_BUILDING_CHECK_NEEDED: {
    title: '허가 없이 고친 건물인지 확인해야 해요 (위반건축물)',
    reason: '공공데이터에는 위반건축물 항목이 없어요.',
    action: '정부24에서 건축물대장을 열람해 확인하세요.',
  },
  NON_RESIDENTIAL: {
    title: '계약할 호실이 주택 용도가 아니에요 (근린생활시설 등)',
    reason:
      'HUG 전세보증금반환보증 대상에서 제외되는 용도예요(근린생활시설 등). 전세대출·보증보험 가입이 어려울 수 있어요.',
    action: '건축물대장에서 호실 용도를 확인하세요.',
  },
  UNIT_PURPOSE_CHECK_NEEDED: {
    title: '계약할 호실 용도를 확인해야 해요',
    reason: '건물에 근린생활시설이 섞여 있는데 계약할 호실 용도를 확인하지 못했어요.',
    action: '건축물대장 전유부(집합건물) 또는 건축물대장에서 호실 용도를 직접 확인하세요.',
  },
  SPECIAL_TERMS_CHECK_NEEDED: {
    title: '특약 확인이 필요해요',
    reason: '계약서에서 특약 칸을 읽지 못했어요. 특약이 없다는 뜻은 아니에요.',
    action: '원본의 특약사항 칸을 직접 확인하세요.',
  },
}

export function flagText(code: string): FlagText {
  return FLAG_TEXT[code] ?? { title: code, reason: '', action: '' }
}

export const PART_LABEL: Record<PartName, string> = {
  price: '시세',
  registry: '등기부',
  special_terms: '특약',
}

export const REASON_LABEL: Record<string, string> = {
  ADDRESS_NOT_FOUND: '주소를 찾지 못함',
  NO_TRADES: '거래 없음',
  API_UNAVAILABLE: '공공 API 사용 불가',
  PARSE_FAILED: '문서를 읽지 못함',
}

export const TERMS_WARNING_LABEL: Record<string, string> = {
  CUSTOM_MARKER_NOT_FOUND: '「※ 기타」 표시를 찾지 못했어요',
  BASE_TERMS_INCOMPLETE: '기본특약 ①-⑥ 중 일부를 읽지 못했어요',
  NO_CUSTOM_TERMS: '직접 쓴 특약이 없어요',
  LOW_OCR_CONFIDENCE: '사진 글자 인식 신뢰도가 낮아요',
  END_MARKER_NOT_FOUND: '특약 칸이 끝나는 곳을 찾지 못했어요',
}
