import { useState } from 'react'
import type { ClauseReview } from '../types/analysis'

const STATUS: Record<ClauseReview['status'], { tag: string; tone: string }> = {
  suggest_example: { tag: '검토할 예시 문구 있음', tone: 'caution' },
  example_matched: { tag: '예시 문구와 일치', tone: 'safe' },
  review_required: { tag: '원본 확인 필요', tone: 'hold' },
  unreadable: { tag: '읽지 못함', tone: 'hold' },
}

/**
 * 특약 문구 검토 (result.clause_review). 등급에는 쓰지 않는 안내라
 * 위험 신호가 아니라 특약 구역 안에 둔다. 서버 문구(description, suggestion)를 그대로 쓴다.
 */
export function ClauseReviewView({ review }: { review: ClauseReview }) {
  const [copied, setCopied] = useState(false)
  const s = STATUS[review.status] ?? { tag: review.status, tone: 'hold' }

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  return (
    <div className="terms__block clause-review">
      <div className="clause-review__head">
        <h3>특약 문구 검토</h3>
        <span className={`tag tag--${s.tone}`}>{s.tag}</span>
      </div>
      <p>{review.description}</p>

      {review.suggestion && (
        <div className="clause-review__suggestion">
          <p className="clause-review__label">{review.suggestion.label}</p>
          <p className="doc-text">{review.suggestion.text}</p>
          <div className="clause-review__foot">
            <button
              type="button"
              className="btn btn--quiet btn--small"
              onClick={() => copy(review.suggestion!.text)}
              aria-live="polite"
            >
              {copied ? '복사했어요' : '문구 복사'}
            </button>
            <p className="side-note">{review.suggestion.notice}</p>
          </div>
        </div>
      )}

      {review.evidence.length > 0 && (
        <details className="flag__source">
          <summary>특약 근거 더 보기</summary>
          <ul className="evidence">
            {review.evidence.map((e) => (
              <li key={e.id}>
                <blockquote>{e.summary}</blockquote>
                <cite>
                  <a href={e.url} target="_blank" rel="noopener noreferrer">
                    {e.title}
                  </a>
                  {e.text_type === 'paraphrase' && <span className="flag__paraphrase">, 원문을 요약한 문장</span>}
                </cite>
              </li>
            ))}
          </ul>
        </details>
      )}
      <p className="side-note">등급이나 위험 신호에는 반영하지 않은 참고용 검토예요.</p>
    </div>
  )
}
