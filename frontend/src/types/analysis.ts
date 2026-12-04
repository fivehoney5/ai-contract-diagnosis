// 서비스 서버(backend/)가 돌려주는 형식. docs/analysis-result.md를 그대로 옮겼다.
// 필드 이름은 백엔드와 맞추기 위해 snake_case를 유지한다.

export type Grade = '안전' | '주의' | '위험' | '판단보류'
export type FlagLevel = '안전' | '주의' | '위험' | '확인필요'
export type HousingType = '아파트' | '오피스텔' | '연립다세대'

export type PartName = 'price' | 'registry' | 'special_terms'
export type PartStatus = 'ok' | 'failed' | 'not_provided'

export interface DataStatusItem {
  part: PartName
  status: PartStatus
  reason_code: string | null
  /** 화면에 그대로 보여 줄 실패 이유 문장 */
  reason: string | null
  /** price 실거래가 조회 실패 때만. 원문 오류(로그·디버그용)라 화면에 쓰지 않는다 */
  reason_detail?: string | null
  /** price 항목만 */
  data_source?: 'api' | 'cache' | 'stale_cache' | null
  data_saved_at?: string | null
}

export interface PropertyInfo {
  address_key: string | null
  address_display: string | null
  housing_type: HousingType | null
  exclusive_area_m2: number | null
  registry_exclusive_area_m2?: number | null
  build_year: number | null
}

export interface PriceCard {
  deposit: number
  senior_amount_used: number | null
  estimated_price: number | null
  sample_count: number | null
  method: string | null
  method_label: string | null
  base_date: string | null
  trade_period: { from: string; to: string } | null
  confidence: '높음' | '중간' | '낮음' | null
  jeonse_ratio: number | null
  senior_burden_ratio: number | null
  other_tenant_deposits: number | null
  confidence_label: string | null
}

export interface RegistrySummary {
  senior_amount_total: number | null
  senior_amount_complete?: boolean
  senior_counts: {
    mortgage: number
    hypothec: number
    jeonse_right: number
    lease_right: number
  }
  senior_amount_missing_count: number
  summary_label: string
}

export interface Flag {
  code: string
  level: FlagLevel
  value: number | null
  threshold: number | null
  source: string
  /**
   * 왜 위험한지 쉬운 한 문장(해요체, PR #69). 등급 모듈이 마지막에 붙인다.
   * 이 기능 전에 한 분석이거나 문장표에 없는 새 코드면 없음(null)
   */
  message?: string | null
}

export type SectionStatus = 'read' | 'empty' | 'failed'
export type ChoiceStatus = 'selected' | 'none_selected' | 'unreadable' | 'not_applicable' | 'not_found'

/** 원본에서 확인할 항목 (④ 분쟁조정 동의, ⑤ 철거·재건축 계획). 등급에는 쓰지 않는 안내 */
export interface CheckItem {
  no: number | string
  topic: string
  choice?: string | null
  choice_status: ChoiceStatus
  /** 화면에 그대로 보여 줄 안내 문구 */
  message: string
}

export interface TermsMasking {
  counts?: Record<string, number>
  residual_risks?: string[]
  /** 외부 LLM으로 보낼 때 가리는 상세 주소 개수 */
  external_address_masked?: number
  is_demo_data?: boolean
  external_send_blocked_by?: 'REAL_DOCUMENT' | 'RESIDUAL_RISK' | null
}

/** 리포트 카드의 공개 근거 (ai/registry_evidence.py) */
export interface CardEvidence {
  id: string
  title: string
  url: string
  summary: string
  /** paraphrase면 원문을 요약한 문장 */
  text_type: string
}

/**
 * 담보권 제한·보증금 반환 지연 특약 검토 (ai/clause_review.py). 등급·신호에는 반영하지 않는 안내.
 * suggest_example: 검토용 예시 문구 제공, example_matched: 확인한 예시 문구와 일치,
 * review_required: 원본 확인 필요, unreadable: 추출 실패 또는 OCR 신뢰도 낮음
 */
export interface ClauseReview {
  status: 'suggest_example' | 'example_matched' | 'review_required' | 'unreadable'
  description: string
  suggestion: { label: string; notice: string; text: string } | null
  evidence: CardEvidence[]
}

/** AI 모듈이 신호마다 붙이는 설명 카드 (ai/report_cards.py) */
export interface ReportCard {
  code: string
  level: FlagLevel
  title: string
  description: string
  actions: string[]
  evidence: CardEvidence[]
}

export interface BaseTerm {
  no: number | string
  text: string
  note?: string | null
  choice?: string | null
  choice_status?: ChoiceStatus
}

export interface CustomTerm {
  no: number | string
  text: string
}

export interface SpecialTerms {
  extraction_status: 'ok' | 'failed'
  masked: boolean
  external_send_allowed: boolean
  page: number | null
  section_text: string | null
  section_status: { base_terms: SectionStatus; custom_terms: SectionStatus }
  form?: 'standard_2023' | 'unknown'
  base_terms?: BaseTerm[]
  /** 표준계약서가 아니면 빈 목록, 추출에 실패하면 없음 */
  check_items?: CheckItem[]
  masking?: TermsMasking
  custom_terms?: CustomTerm[]
  custom_terms_text?: string | null
  warnings?: string[]
}

export interface AnalysisResult {
  analysis_id: string
  analyzed_at: string
  grade: Grade
  data_status: { overall: 'complete' | 'incomplete'; items: DataStatusItem[] }
  property: PropertyInfo | null
  price_card: PriceCard | null
  registry_summary: RegistrySummary | null
  flags: Flag[]
  special_terms: SpecialTerms | null
  /** 서버가 저장 전에 붙인다. 예전 결과에는 없으므로 빈 목록으로 다룬다 */
  report_cards?: ReportCard[]
  /** 특약 추출 결과가 있는 새 분석에만 있다. 예전 결과·계약서 미제출이면 없음 */
  clause_review?: ClauseReview
}

export interface InputSummary {
  address: string
  property_type: HousingType
  deposit: number
  area_m2: number | null
  dong_nm: string | null
  ho_nm: string | null
  /** 다가구 등 다른 세대 보증금 합계(원). 입력하지 않았거나 예전 분석이면 null·없음 */
  other_tenant_deposits?: number | null
  registry_uploaded: boolean
  registry_pages: number
  contract_pages: number
}

/** 재확인 비교에서 처음 값과 지금 값 */
export interface BeforeAfter<T> {
  before: T
  after: T
}

/** 재확인으로 새로 생기거나 사라진 신호 (title은 서버가 붙인 짧은 이름) */
export interface ComparedFlag {
  code: string
  level: FlagLevel | null
  title: string
}

/** 재확인에서 소유자가 바뀌었는지. 이름은 쓰지 않고 소유권이전 건수와 마지막 접수일만 비교한다 */
export interface RecheckOwnership {
  ownership_transfer_count: BeforeAfter<number | null>
  last_ownership_date: BeforeAfter<string | null>
  changed: boolean
}

/**
 * 등기부 재확인 비교 (backend/app/services/recheck_compare.py, PR #49).
 * compared가 아니면 changed·alert는 null이고 summary에 비교하지 못한 이유가 온다.
 * no_baseline: 처음 분석에 읽은 등기부가 없음, failed: 새 등기부를 못 읽음,
 * address_mismatch: 새 등기부 주소가 입력 주소와 달라 다른 집일 수 있어 비교하지 않음
 */
export interface RecheckComparison {
  status: 'compared' | 'no_baseline' | 'failed' | 'address_mismatch'
  changed: boolean | null
  /**
   * 선순위 합계·건수가 늘었거나, 위험·주의 신호가 새로 생기거나 신호 건수가 늘었거나,
   * 소유자가 바뀌었거나, 등급이 나빠졌으면 true
   */
  alert: boolean | null
  grade: BeforeAfter<Grade | null>
  senior_amount_total?: BeforeAfter<number | null>
  senior_burden_ratio?: BeforeAfter<number | null>
  senior_counts_changed?: Record<string, BeforeAfter<number>>
  flags_added?: ComparedFlag[]
  flags_removed?: ComparedFlag[]
  /** 양쪽에 있지만 건수(value)가 늘어난 등기부 신호. 예: 가압류 1건 → 2건 */
  flags_increased?: (ComparedFlag & BeforeAfter<number | null>)[]
  /** 이 기능 전에 한 분석과 비교하면 없음 */
  ownership?: RecheckOwnership
  /** 화면에 그대로 보여 줄 문장 목록 */
  summary: string[]
}

/** POST /api/analyses, POST /api/analyses/{id}/recheck, GET /api/analyses/{id} 응답 */
export interface AnalysisRecord {
  analysis_id: string
  created_at: string
  input: InputSummary
  result: AnalysisResult
  notes: string[]
  /** 등기부 재확인 분석이면 처음 분석 id */
  recheck_of?: string
  /** 등기부 재확인 분석이면 처음 분석과 비교한 결과 */
  comparison?: RecheckComparison | null
}

/** GET /api/analyses 목록 한 줄 */
export interface AnalysisListItem {
  analysis_id: string
  created_at: string
  grade: Grade | null
  address: string | null
  /** 등기부 재확인 분석이면 처음 분석 id. 예전 서버 응답에는 없음 */
  recheck_of?: string | null
}

export interface AnalysisRequest {
  address: string
  property_type: HousingType
  deposit: number
  area_m2?: number
  dong_nm?: string
  ho_nm?: string
  other_tenant_deposits?: number
  registry_files: File[]
  contract_files: File[]
}
