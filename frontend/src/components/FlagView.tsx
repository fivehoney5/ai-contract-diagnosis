import type { Flag, ReportCard } from '../types/analysis'
import { formatPercent, toneOfLevel } from '../utils/format'
import { FLAG_TEXT, flagText } from '../utils/labels'

function measure(flag: Flag, unit: 'ratio' | 'count' | 'days' | undefined): string | null {
  if (flag.value === null || flag.value === undefined) return null
  if (unit === 'ratio') {
    const th = flag.threshold !== null ? ` (기준 ${formatPercent(flag.threshold)})` : ''
    return `${formatPercent(flag.value)}${th}`
  }
  if (unit === 'count') return `${flag.value}건`
  if (unit === 'days') return `발급 후 ${flag.value}일`
  return null
}

/**
 * 위험 신호 하나. 제목 앞 네모 표식의 색이 level.
 * 제목 밑에 왜 위험한지 쉬운 한 문장(flags[].message, 없으면 labels.ts의 reason)을 보이고,
 * 자세한 설명과 출처는 같은 카드의 「근거 더 보기」에 접어 둔다.
 * AI 모듈의 리포트 카드(report_cards)가 있으면 카드의 설명·할 일·공개 근거를 쓰고,
 * 없으면 labels.ts의 기본 문구를 쓴다.
 */
export function FlagView({ flag, card }: { flag: Flag; card?: ReportCard }) {
  const tone = toneOfLevel(flag.level)
  const text = flagText(flag.code)
  // 문구표에 없는 새 코드는 코드 이름 대신 카드 제목을 보여 준다
  const title = FLAG_TEXT[flag.code] ? text.title : (card?.title ?? text.title)
  const message = flag.message || text.reason || card?.description
  const detail = card?.description && card.description !== message ? card.description : null
  const m = measure(flag, text.unit)
  const actions = card && card.actions.length > 0 ? card.actions : text.action ? [text.action] : []
  const evidence = card?.evidence ?? []

  return (
    <article className={`risk-item risk-item--${tone}`}>
      <header className="risk-item__head">
        <h3>
          <span className="risk-item__mark" aria-hidden="true" />
          {title}
        </h3>
        <span className={`tag tag--${tone}`}>{flag.level}</span>
      </header>
      {message && <p className="risk-item__reason flag__message">{message}</p>}
      {m && <p className="risk-item__reason flag__value">{m}</p>}
      {actions.length === 1 && (
        <p className="risk-item__action">
          <strong>할 일</strong>
          {actions[0]}
        </p>
      )}
      {actions.length > 1 && (
        <div className="risk-item__action">
          <strong>할 일</strong>
          <ul className="flag__actions">
            {actions.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}
      {(detail || evidence.length > 0 || flag.source) && (
        <details className="flag__source">
          <summary>근거 더 보기</summary>
          {detail && <p>{detail}</p>}
          {evidence.length > 0 && (
            <div className="flag__evidence">
              <h4>참고한 공개 자료</h4>
              <ul className="evidence">
                {evidence.map((e) => (
                  <li key={e.id}>
                    {/* ai/report_cards.py가 첫 근거의 요약을 설명 끝에 붙이므로, 이미 보인 문장은 출처만 남긴다 */}
                    {!(detail || message)?.includes(e.summary) && <blockquote>{e.summary}</blockquote>}
                    <cite>
                      <a href={e.url} target="_blank" rel="noopener noreferrer">
                        {e.title}
                      </a>
                      {e.text_type === 'paraphrase' && <span className="flag__paraphrase">, 원문을 요약한 문장</span>}
                    </cite>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {flag.source && (
            <p>
              <cite>{flag.source}</cite>
            </p>
          )}
        </details>
      )}
    </article>
  )
}
