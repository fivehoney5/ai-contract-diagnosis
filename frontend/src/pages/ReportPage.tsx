import { useEffect, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router'
import { ApiError, getAnalysis } from '../api'
import { ClauseReviewView } from '../components/ClauseReviewView'
import { FlagView } from '../components/FlagView'
import { GradeSeal } from '../components/GradeSeal'
import { Term } from '../components/Term'
import { RecheckForm, RecheckResult } from '../components/Recheck'
import { formatDate, formatDateTime, formatKRW, formatPercent, toneOfLevel, type Tone } from '../utils/format'
import { PART_LABEL, REASON_LABEL, TERMS_WARNING_LABEL, flagText } from '../utils/labels'
import type { AnalysisRecord, ClauseReview, DataStatusItem, Flag, Grade, SpecialTerms } from '../types/analysis'
import { NotFoundPage } from './NotFoundPage'

const SUMMARY: Record<Grade, string> = {
  위험: '이대로 계약하면 보증금을 잃을 수 있어요. 아래 위험 신호가 해결되기 전에는 계약을 다시 생각해 보세요.',
  주의: '확인하고 고쳐야 할 부분이 있어요. 아래 할 일을 마친 뒤 계약하세요.',
  안전: '큰 위험 신호는 찾지 못했어요. 그래도 「직접 확인할 것」은 빠뜨리지 말고 챙기세요.',
  판단보류: '판단에 필요한 정보가 모자라 등급을 정하지 못했어요. 안전하다는 뜻이 아니에요. 아래 빠진 부분을 채워 다시 분석해 주세요.',
}

// 전세가율·선순위 부담률 판정 구간 (12/2 논의: 70%·80% 유지, document/risk/config.py와 같은 값).
// 서비스가 정한 판정이고, HUG 자료는 선순위 부담률의 참고 출처로만 따로 보여 준다.
const RATIO_JUDGEMENT = '서비스 판정: 70% 이상~80% 이하 주의, 80% 초과 위험'
const SENIOR_REFERENCE = '참고: HUG 반환보증 보증료 구간(70%·80%) 및 등기부 확인 안내'

const BAND_LABEL: Record<Tone, string> = { safe: '안전 구간', caution: '주의 구간', danger: '위험 구간', hold: '' }

/**
 * 비율 숫자의 색은 전체 등급이 아니라 그 비율 자체의 구간으로 정한다.
 * 신탁등기 등 다른 이유로 등급이 위험이어도 부담률이 70% 미만이면 안전 색이다.
 * 구간은 등급 모듈이 이미 정한 신호(JEONSE_RATIO_HIGH·SENIOR_BURDEN_HIGH)의 level을 따른다.
 * 반올림 전 값으로 판정하고, 시세 신뢰도가 낮으면 위험을 주의로 낮추므로 화면에서 70%·80%를 다시 비교하지 않는다.
 * 신호가 없으면 70% 미만이라 안전.
 *
 * 값을 믿을 수 없으면(unreliable) 칠하지 않는다 (PR #90 리뷰). 비율 신호가 없다고 70% 미만이라고 볼 수 없어서,
 * 초록 「안전 구간」이 위의 안내와 어긋나기 때문이다. 어떤 경우가 그런지는 아래 seniorIncomplete와 호출부를 본다.
 */
function ratioTone(flags: Flag[], code: string, value: number | null, unreliable: boolean): Tone | null {
  if (value === null || unreliable) return null
  const flag = flags.find((f) => f.code === code)
  return flag ? toneOfLevel(flag.level) : 'safe'
}

/**
 * 선순위 부담률의 선순위 값이 불완전한지. 다가구 등(HIDDEN_SENIOR_CLAIM_CHECK_NEEDED)인데 다른 세대 보증금을
 * 입력하지 않았으면(price_card.other_tenant_deposits가 null) 등기부 선순위만으로 계산한 값이라 실제 부담률은 더 높을 수 있다.
 * 등급과 상관없이 본다: 등급 규칙은 위험 신호를 판단보류보다 먼저 보므로, 신탁·가압류가 함께 있으면 등급은 위험이어도
 * 선순위 값은 여전히 불완전하다. document/risk/grader.py decide_grade의 3-1 조건과 같다.
 */
function seniorIncomplete(flags: Flag[], otherTenantDeposits: number | null | undefined): boolean {
  return flags.some((f) => f.code === 'HIDDEN_SENIOR_CLAIM_CHECK_NEEDED') && otherTenantDeposits == null
}

function RatioValue({ value, tone }: { value: number | null; tone: Tone | null }) {
  if (value === null) return <dd>계산 못 함</dd>
  return (
    <dd className={tone ? `is-${tone}` : undefined}>
      {formatPercent(value)}
      {tone && BAND_LABEL[tone] && <span className="visually-hidden"> ({BAND_LABEL[tone]})</span>}
    </dd>
  )
}

export function ReportPage() {
  const { id = '' } = useParams()
  const location = useLocation()
  const passed = location.state as AnalysisRecord | null
  // 분석 직후에는 업로드 화면이 넘겨준 결과를 바로 쓰고, 이력에서 열면 서버에서 불러온다.
  // id가 바뀌면 key 때문에 새로 그려져 상태가 처음부터 시작된다.
  return <ReportLoader key={id} id={id} initial={passed && passed.analysis_id === id ? passed : null} />
}

function ReportLoader({ id, initial }: { id: string; initial: AnalysisRecord | null }) {
  const [record, setRecord] = useState<AnalysisRecord | null>(initial)
  const [error, setError] = useState<ApiError | null>(null)
  const needFetch = initial === null

  useEffect(() => {
    if (!needFetch) return
    let alive = true
    getAnalysis(id)
      .then((r) => alive && setRecord(r))
      .catch((e: unknown) => alive && setError(e instanceof ApiError ? e : new ApiError(0, String(e))))
    return () => {
      alive = false
    }
  }, [id, needFetch])

  if (error?.status === 404) return <NotFoundPage />
  if (error) {
    return (
      <div className="narrow empty">
        <h1>리포트를 불러오지 못했어요</h1>
        <p>{error.message}</p>
        <Link to="/history" className="btn btn--primary">
          분석 이력 보기
        </Link>
      </div>
    )
  }
  if (!record) {
    return (
      <div className="narrow empty" aria-busy="true">
        <p>리포트를 불러오고 있어요…</p>
      </div>
    )
  }
  return <Report record={record} />
}

function Report({ record }: { record: AnalysisRecord }) {
  const r = record.result
  const input = record.input
  const prop = r.property
  const registryArea = prop?.registry_exclusive_area_m2
  const displayedArea = input.area_m2 ?? prop?.exclusive_area_m2
  const areaMismatch = input.area_m2 != null && registryArea != null && Math.abs(input.area_m2 - registryArea) >= 0.005
  const card = r.price_card
  const reg = r.registry_summary
  const signals = r.flags.filter((f) => f.level !== '확인필요')
  const checks = r.flags.filter((f) => f.level === '확인필요')
  // AI 모듈이 붙인 설명 카드. 신호 코드로 찾아 붙이고, 예전 결과처럼 없으면 기본 문구로 보여 준다
  const cards = new Map((r.report_cards ?? []).map((c) => [c.code, c]))
  // 판단보류 이유: 시세·등기부만. 특약은 못 읽거나 안 올려도 전체 등급을 바꾸지 않는다 (docs/analysis-result.md 특약 표시)
  const missing = r.data_status.items.filter((i) => i.status !== 'ok' && i.part !== 'special_terms')
  const priceItem = r.data_status.items.find((i) => i.part === 'price')
  // 등기부 사진을 일부만 읽었거나 신뢰도가 낮으면 서버가 reason에 이유를 적어 준다 (PR #35)
  const registryItem = r.data_status.items.find((i) => i.part === 'registry')
  const hold = r.grade === '판단보류'
  // 근린생활시설 등 비주거 호실이면 시세·등기부가 빠져도 등급이 판단보류가 아니라 최소 주의다 (PR #44, 팀 합의 2026-12-02)
  const nonResidential = r.flags.find((f) => f.code === 'NON_RESIDENTIAL')

  return (
    <article className="report">
      <header className="report__head">
        <div className="report__title">
          <p className="report__date">{formatDateTime(r.analyzed_at ?? record.created_at)} 분석</p>
          <h1>{prop?.address_display ?? input.address}</h1>
          <dl className="report__facts">
            <div>
              <dt>보증금</dt>
              <dd>{formatKRW(input.deposit)}</dd>
            </div>
            <div>
              <dt>유형</dt>
              <dd>{prop?.housing_type ?? input.property_type}</dd>
            </div>
            {displayedArea != null && (
              <div>
                <dt>
                  <Term term="전용면적">{input.area_m2 != null ? '입력 전용면적' : '전용면적'}</Term>
                </dt>
                <dd>{displayedArea}㎡</dd>
              </div>
            )}
            {prop?.build_year && (
              <div>
                <dt>준공</dt>
                <dd>{prop.build_year}년</dd>
              </div>
            )}
          </dl>
          <p className="report__summary">{SUMMARY[r.grade]}</p>
          <p className="report__disclaimer" role="note">
            <strong>참고용 진단이에요.</strong> 올려 주신 서류와 공공 데이터로 계산한 결과이며 법적 판단이 아니에요. 계약 전에
            공인중개사나 법률 전문가에게 꼭 확인받으세요.
          </p>
        </div>
        <GradeSeal grade={r.grade} />
      </header>

      <div className="report__body">
        <div className="report__main">
          {record.recheck_of && <RecheckResult baseId={record.recheck_of} comparison={record.comparison} />}

          {nonResidential && (
            <section className="notice notice--caution" aria-labelledby="non-residential">
              <h2 id="non-residential">주거용이 아닌 호실이에요 (근린생활시설 등)</h2>
              {/* 왜 위험한지·할 일은 아래 NON_RESIDENTIAL 신호 카드(flags[].message)에 있어 여기선 등급 설명만 한다 (PR #70 리뷰) */}
              <p>
                {/* 주소 불일치면 등급 모듈이 근생보다 먼저 판단보류로 정한다. 그때 "최소 주의"라고 쓰면 등급과 어긋난다 */}
                {hold
                  ? r.flags.some((f) => f.code === 'REGISTRY_ADDRESS_MISMATCH')
                    ? '주거용이 아닌 호실이지만, 입력한 주소와 등기부 주소가 달라 등급은 「판단보류」예요.'
                    : '주거용이 아닌 호실이지만, 다른 이유로 등급은 「판단보류」예요.'
                  : '주거용이 아닌 호실이라 등급을 최소 「주의」로 정했어요.'}{' '}
                이유와 할 일은 아래 위험 신호에서 볼 수 있어요.
              </p>
            </section>
          )}

          {/* 빠진 자료 안내는 등급과 상관없이 띄운다. 근생이라 등급이 주의여도 시세·등기부가 빠졌으면 알려야 한다 (PR #44) */}
          {(hold || missing.length > 0) && (
            <section className="notice notice--hold">
              <h2>{hold ? '등급을 정하지 못한 이유' : '빠진 자료가 있어요'}</h2>
              {!hold && <p>아래 자료가 없어 그 부분의 위험은 확인하지 못했어요. 등급은 확인한 내용만으로 정했어요.</p>}
              <ul>
                {missing.map((i) => (
                  <li key={i.part}>
                    <strong>{PART_LABEL[i.part]}</strong>: {partReason(i)}
                  </li>
                ))}
                {hold && r.flags.some((f) => f.code === 'REGISTRY_ADDRESS_MISMATCH') && (
                  <li>
                    <strong>주소</strong>: {flagText('REGISTRY_ADDRESS_MISMATCH').title}
                  </li>
                )}
                {hold && r.flags.some((f) => f.code === 'HIDDEN_SENIOR_CLAIM_CHECK_NEEDED') && (
                  <li>
                    <strong>선순위</strong>: 집합건물이 아니거나(다가구 등) 등기부 사진으로 건물 유형을 확인하지 못해, 다른 세대
                    보증금을 알아야 선순위 부담률을 계산할 수 있어요. 새 분석에서 「다른 세대의 선순위 보증금 합계」를
                    입력하면 다시 계산해요.
                  </li>
                )}
                {hold && missing.length === 0 && card?.senior_burden_ratio === null && (
                  <li>
                    <strong>선순위</strong>: 선순위 금액을 몰라 부담률을 계산하지 못했어요.
                  </li>
                )}
              </ul>
            </section>
          )}

          <section className="report__section" aria-labelledby="signals">
            <h2 id="signals">위험 신호 {signals.length}개</h2>
            {signals.length === 0 ? (
              <p className="empty">찾은 위험 신호가 없어요.</p>
            ) : (
              <div className="stack">
                {signals.map((f) => (
                  <FlagView key={f.code} flag={f} card={cards.get(f.code)} />
                ))}
              </div>
            )}
          </section>

          {checks.length > 0 && (
            <section className="report__section" aria-labelledby="checks">
              <h2 id="checks">직접 확인할 것 {checks.length}개</h2>
              <p className="section-lede">서류만으로는 알 수 없어 직접 확인해야 하는 항목이에요. 등급에는 넣지 않았어요.</p>
              <div className="stack">
                {checks.map((f) => (
                  <FlagView key={f.code} flag={f} card={cards.get(f.code)} />
                ))}
              </div>
            </section>
          )}

          <SpecialTermsSection terms={r.special_terms} contractPages={input.contract_pages} reviews={r.clause_reviews?.length ? r.clause_reviews : r.clause_review ? [r.clause_review] : []} />

          {record.notes.length > 0 && (
            <section className="report__section" aria-labelledby="notes">
              <h2 id="notes">분석 메모</h2>
              <ul className="notes">
                {record.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </section>
          )}

          {/* 재확인 결과에서 다시 올려도 처음 분석과 비교한다 */}
          <RecheckForm baseId={record.recheck_of ?? record.analysis_id} />
        </div>

        <aside className="report__side">
          <section className="side-block">
            <h2>시세와 비율</h2>
            {card && card.estimated_price !== null ? (
              <>
                <dl className="figures">
                  <div>
                    <dt>
                      <Term term="추정 시세" />
                    </dt>
                    <dd>{formatKRW(card.estimated_price)}</dd>
                  </div>
                  <div>
                    <dt>
                      <Term term="전세가율">전세가율 (보증금 ÷ 시세)</Term>
                    </dt>
                    {/* 판단보류(주소 불일치 등)면 값을 믿을 수 없어 칠하지 않는다. 전세가율은 선순위를 쓰지 않아 다른 세대 보증금과는 무관 */}
                    <RatioValue value={card.jeonse_ratio} tone={ratioTone(r.flags, 'JEONSE_RATIO_HIGH', card.jeonse_ratio, hold)} />
                    <dd className="figures__basis">{RATIO_JUDGEMENT}</dd>
                  </div>
                  <div className="is-key">
                    <dt>
                      <Term term="선순위 부담률">선순위 부담률 ((선순위 + 보증금) ÷ 시세)</Term>
                    </dt>
                    {/* 판단보류이거나, 등급과 상관없이 다른 세대 보증금을 몰라 선순위가 불완전하면 칠하지 않는다 */}
                    <RatioValue
                      value={card.senior_burden_ratio}
                      tone={ratioTone(
                        r.flags,
                        'SENIOR_BURDEN_HIGH',
                        card.senior_burden_ratio,
                        hold || seniorIncomplete(r.flags, card.other_tenant_deposits),
                      )}
                    />
                    <dd className="figures__basis">{RATIO_JUDGEMENT}</dd>
                    {/* HUG 자료는 선순위 부담률에만 붙는 참고 출처다. 서비스 등급이 HUG 공식 판정으로 읽히지 않게 따로 적는다 */}
                    <dd className="figures__basis figures__basis--ref">{SENIOR_REFERENCE}</dd>
                  </div>
                </dl>
                {card.confidence_label && <p className="tag tag--caution side-tag">{card.confidence_label}</p>}
                <p className="side-note">
                  {card.method_label ?? '시세 산정'}
                  {card.sample_count ? `, 거래 ${card.sample_count}건` : ''}
                  {card.confidence && (
                    <>
                      {/* 풀이가 열리면 다음 줄로 넘어가므로, 값(높음·낮음)까지 용어 쪽에 붙여 문장이 끊기지 않게 한다 */}
                      , <Term term="신뢰도">신뢰도 {card.confidence}</Term>

                    </>
                  )}
                  {card.trade_period ? ` (${formatDate(card.trade_period.from)}–${formatDate(card.trade_period.to)})` : ''}
                </p>
              </>
            ) : (
              <p className="side-note">{priceItem ? partReason(priceItem) : '시세를 구하지 못했어요.'}</p>
            )}
            {priceItem?.data_source === 'stale_cache' && (
              <p className="field__warn">
                공공 API가 응답하지 않아
                {priceItem.data_saved_at ? ` ${formatDateTime(priceItem.data_saved_at)}에` : ''} 저장해 둔 거래 자료로
                계산했어요.
              </p>
            )}
          </section>

          <section className="side-block">
            <h2>
              <Term term="선순위">선순위 권리</Term>
            </h2>
            {reg ? (
              <>
                <dl className="figures">
                  {/* 금액에는 따로 정한 구간이 없어 색을 칠하지 않는다. 위험한지는 위 선순위 부담률 색으로 본다 */}
                  <div className="is-key">
                    <dt>선순위 금액 합계</dt>
                    <dd>{reg.senior_amount_total !== null ? formatKRW(reg.senior_amount_total) : '모름'}</dd>
                  </div>
                  {card?.senior_amount_used !== null && card?.senior_amount_used !== undefined && (
                    <div>
                      <dt>계산에 쓴 금액</dt>
                      <dd>{formatKRW(card.senior_amount_used)}</dd>
                    </div>
                  )}
                </dl>
                <p className="side-note">{reg.summary_label}</p>
                {/* summary_label은 서버 문자열이라 안을 쪼개지 않고, 건수가 있는 용어만 아래 줄에 풀이 버튼을 단다 */}
                {(reg.senior_counts.mortgage > 0 || reg.senior_counts.jeonse_right > 0) && (
                  <p className="side-note">
                    {reg.senior_counts.mortgage > 0 && <Term term="근저당" />}
                    {reg.senior_counts.mortgage > 0 && reg.senior_counts.jeonse_right > 0 && ' · '}
                    {reg.senior_counts.jeonse_right > 0 && <Term term="전세권" />}
                  </p>
                )}
                {reg.senior_amount_missing_count > 0 && (
                  <p className="field__warn">금액을 읽지 못한 등기 {reg.senior_amount_missing_count}건이 있어요.</p>
                )}
                <p className="side-note">근저당은 채권최고액 기준이에요.</p>
              </>
            ) : (
              <p className="side-note">
                {registryItem && registryItem.status !== 'ok'
                  ? partReason(registryItem)
                  : input.registry_uploaded
                    ? '등기부를 읽지 못했어요.'
                    : '등기부를 올리지 않았어요.'}
              </p>
            )}
          </section>

          <section className="side-block">
            <h2>분석에 쓴 자료</h2>
            <ul className="parts">
              {r.data_status.items.map((i) => (
                <li key={i.part} className={`parts__item is-${i.status}`}>
                  <span className="parts__name">{PART_LABEL[i.part]}</span>
                  <span className="parts__state">{statusLabel(i)}</span>
                </li>
              ))}
            </ul>
          </section>

          {areaMismatch && (
            <p role="note">
              입력한 전용면적은 {input.area_m2}㎡이고 등기부에서 읽은 값은 {registryArea}㎡예요.
              시세 계산에는 입력값을 우선 사용해요. 원본을 확인한 뒤 필요한 경우 값을 고쳐 다시 분석해 주세요.
            </p>
          )}
          <Link
            to="/"
            state={{ correction: { ...input, area_m2: displayedArea } }}
            className="btn btn--quiet btn--small"
          >
            입력값 고쳐 다시 분석하기
          </Link>
          <Link to="/" className="btn btn--quiet btn--small">
            다른 서류 분석하기
          </Link>
        </aside>
      </div>
    </article>
  )
}

function statusLabel(i: DataStatusItem): string {
  if (i.status === 'ok') return '읽음'
  // 시세는 사용자가 올리는 자료가 아니라 서버가 계산하는 값이다
  if (i.status === 'not_provided') return i.part === 'price' ? '계산 안 함' : '안 올림'
  return i.reason_code ? (REASON_LABEL[i.reason_code] ?? '실패') : '실패'
}

function partReason(i: DataStatusItem): string {
  if (i.reason) return i.reason
  if (i.status === 'not_provided') {
    if (i.part === 'registry') return '등기부를 올리지 않았어요.'
    if (i.part === 'special_terms') return '계약서를 올리지 않았어요.'
    return '시세를 계산하지 않았어요.'
  }
  return statusLabel(i)
}

function SpecialTermsSection({
  terms,
  contractPages,
  reviews,
}: {
  terms: SpecialTerms | null
  contractPages: number
  reviews: ClauseReview[]
}) {
  return (
    <section className="report__section" aria-labelledby="terms">
      <h2 id="terms">계약서 특약</h2>
      {!terms ? (
        <p className="empty">
          {contractPages > 0 ? '계약서에서 특약을 확인하지 못했어요.' : '계약서를 올리지 않아 특약은 보지 않았어요.'}
        </p>
      ) : terms.extraction_status === 'failed' ? (
        <div className="notice notice--caution">
          <h3>특약 칸을 읽지 못했어요</h3>
          <p>특약이 없다는 뜻이 아니에요. 계약서 원본의 특약사항 칸을 직접 확인하거나, 더 선명한 사진으로 다시 올려 주세요.</p>
        </div>
      ) : (
        <TermsBody terms={terms} />
      )}
      {/* 담보권 제한 특약 검토: 서버가 붙였을 때만 (PR #29 이후 새 분석) */}
      {terms && reviews.map(review => (
        <ClauseReviewView key={review.description} review={review} />
      ))}
    </section>
  )
}

// 기본특약 번호. 서버는 no를 1-6 정수로 주고 본문에서 ①을 떼지만, 문자열·원문자로 와도 같은 번호로 본다.
const CIRCLED = '①②③④⑤⑥⑦⑧⑨⑩'

function termNo(no: number | string | null | undefined): number | null {
  if (typeof no === 'number') return Number.isFinite(no) ? no : null
  if (typeof no !== 'string') return null
  const s = no.trim()
  const circled = CIRCLED.indexOf(s.charAt(0))
  if (circled >= 0) return circled + 1
  const n = Number.parseInt(s, 10)
  return Number.isNaN(n) ? null : n
}

/**
 * <li value>로 넘길 원본 번호. 목록 표시는 terms__no로 하지만, <ol>이 1, 2, 3으로 다시 세지 않게
 * 정수 번호일 때만 value를 준다. "(2)"·"-" 같은 번호는 정수가 아니라 넘기지 않는다.
 */
function listValue(no: number | string | null | undefined): number | undefined {
  if (typeof no === 'number') return Number.isInteger(no) ? no : undefined
  if (typeof no === 'string' && /^\d+$/.test(no.trim())) return Number.parseInt(no, 10)
  return undefined
}

/** 직접 쓴 특약 번호. 숫자면 "1.", "(2)"·"-" 같은 문자열은 그대로, 없으면 순서대로 붙인다. */
function customNo(no: number | string | null | undefined, index: number): string {
  if (typeof no === 'number' && Number.isFinite(no)) return `${no}.`
  if (typeof no === 'string' && no.trim()) {
    const s = no.trim()
    return /^\d+$/.test(s) ? `${s}.` : s
  }
  return `${index + 1}.`
}

/** 본문 앞에 남은 원문자 번호를 지운다. 번호는 목록에서 한 번만 보여 준다. */
function stripCircled(text: string): string {
  return text.replace(new RegExp(`^\\s*[${CIRCLED}]\\s*`), '')
}

function TermsBody({ terms }: { terms: SpecialTerms }) {
  const base = terms.base_terms ?? []
  const custom = terms.custom_terms ?? []
  const checkItems = terms.check_items ?? []
  const checkNos = new Set(checkItems.map((c) => termNo(c.no)).filter((n): n is number => n !== null))
  const st = terms.section_status
  const hasStructured = base.length > 0 || custom.length > 0 || terms.custom_terms_text !== undefined

  return (
    <div className="terms">
      <p className="section-lede">
        {terms.page ? `계약서 ${terms.page}쪽부터 읽었어요. ` : ''}
        {terms.masked ? '이름·주민등록번호·연락처·계좌는 가렸어요.' : ''}
        {terms.form === 'standard_2023' ? ' 2023년 개정 표준계약서 양식이에요.' : ''}
      </p>

      {hasStructured ? (
        <>
          <div className="terms__block">
            <h3>기본특약 ①-⑥ (양식에 인쇄된 문구)</h3>
            {st.base_terms === 'failed' ? (
              <p className="field__warn">기본특약 칸을 읽지 못했어요.</p>
            ) : base.length === 0 ? (
              <p className="side-note">기본특약이 없는 양식이에요.</p>
            ) : (
              <ol className="terms__list terms__list--base">
                {base.map((t, i) => {
                  const n = termNo(t.no)
                  // check_items에 있는 번호(④⑤⑥)는 판정하지 않는 안내 항목이라 선택 태그를 붙이지 않는다.
                  // 내용은 아래 「원본에서 확인할 항목」에 한 번만 보여 준다 (docs/analysis-result.md 팀 합의).
                  const isCheckItem = n !== null && checkNos.has(n)
                  return (
                    <li key={`${t.no ?? 'x'}-${i}`} value={n ?? undefined}>
                      <p className="doc-text">
                        {n !== null && <span className="terms__no">{CIRCLED[n - 1] ?? `${n}.`}</span>}
                        {stripCircled(t.text)}
                      </p>
                      {isCheckItem ? (
                        <span className="tag tag--hold">아래 「원본에서 확인할 항목」 참고</span>
                      ) : (
                        <>
                          {t.choice_status === 'selected' && t.choice && (
                            <span className="tag tag--safe">선택: {t.choice}</span>
                          )}
                          {t.choice_status === 'none_selected' && <span className="tag tag--caution">선택한 칸 없음</span>}
                          {t.choice_status === 'unreadable' && (
                            <span className="tag tag--caution">체크 표시를 읽지 못함, 원본에서 확인</span>
                          )}
                        </>
                      )}
                      {t.note && <p className="side-note">{t.note}</p>}
                    </li>
                  )
                })}
              </ol>
            )}
          </div>

          {checkItems.length > 0 && (
            <div className="terms__block terms__block--check">
              <h3>원본에서 확인할 항목</h3>
              <p className="side-note">자동 판정이나 등급에는 쓰지 않아요. 계약서 원본을 보고 직접 확인해 주세요.</p>
              <ul className="check-items">
                {checkItems.map((c) => (
                  <li key={String(c.no)}>{c.message}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="terms__block">
            <h3>※ 기타 (당사자가 직접 쓴 특약)</h3>
            {st.custom_terms === 'failed' ? (
              <p className="field__warn">직접 쓴 특약 칸을 읽지 못했어요. 특약이 없다는 뜻은 아니에요.</p>
            ) : st.custom_terms === 'empty' ? (
              // 팀 합의(docs/analysis-result.md): "특약 없음"은 section_status.custom_terms가 empty일 때만 쓴다
              <p className="side-note">직접 쓴 특약이 없어요.</p>
            ) : custom.length === 0 ? (
              <p className="side-note">직접 쓴 특약을 나눠 읽지 못했어요. 계약서 원본의 ※ 기타 칸을 확인해 주세요.</p>
            ) : (
              // 서버는 번호를 text에서 빼고 no에만 둔다 (PR #33). 목록 번호 대신 no를 그대로 붙여 원본 번호를 지킨다
              <ol className="terms__list terms__list--base">
                {custom.map((t, i) => (
                  <li key={`${t.no ?? 'x'}-${i}`} value={listValue(t.no)}>
                    <p className="doc-text">
                      <span className="terms__no">{customNo(t.no, i)}</span>
                      {t.text}
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </>
      ) : (
        terms.section_text && <p className="doc-text terms__raw">{terms.section_text}</p>
      )}

      {terms.warnings && terms.warnings.filter((w) => w !== 'NO_CUSTOM_TERMS').length > 0 && (
        <ul className="notes">
          {terms.warnings
            .filter((w) => w !== 'NO_CUSTOM_TERMS')
            .map((w) => (
              <li key={w}>{TERMS_WARNING_LABEL[w] ?? w}</li>
            ))}
        </ul>
      )}
    </div>
  )
}
