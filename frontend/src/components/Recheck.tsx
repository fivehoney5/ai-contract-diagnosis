import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { cancelRegistryReminders, getRegistryReminders, recheckAnalysis, scheduleRegistryReminders } from '../api'
import { checkFiles } from '../utils/files'
import type { RecheckComparison } from '../types/analysis'
import { DropZone } from './DropZone'
import { ProgressSteps } from './ProgressSteps'

// backend/app/api/routes/analyses.py recheck_registry: 처음 입력값으로 다시 분석한 뒤 처음 결과와 비교
const STEPS = [
  '새 등기부에서 선순위 권리를 읽고 있어요',
  '처음 입력한 주소·보증금으로 다시 계산하고 있어요',
  '처음 분석과 비교하고 있어요',
]

function RecheckReminder({ baseId }: { baseId: string }) {
  const [paymentTime, setPaymentTime] = useState('')
  const [error, setError] = useState('')
  const [downloaded, setDownloaded] = useState(false)

  const [monitorUntil, setMonitorUntil] = useState('')
  const [email, setEmail] = useState<Awaited<ReturnType<typeof getRegistryReminders>> | null>(null)
  const [saving, setSaving] = useState(false)
  const [status, setStatus] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    getRegistryReminders(baseId, controller.signal)
      .then(setEmail)
      .catch(() => {})
    return () => controller.abort()
  }, [baseId])

  async function updateEmail(cancel: boolean) {
    setError('')
    setStatus('')
    if (!cancel && !(new Date(`${paymentTime}:00+09:00`).getTime() > Date.now() + 30 * 60_000)) {
      setError('현재보다 30분 넘게 남은 잔금 일시를 입력해 주세요.')
      return
    }
    setSaving(true)
    try {
      const result = cancel
        ? await cancelRegistryReminders(baseId)
        : await scheduleRegistryReminders(
          baseId, `${paymentTime}:00+09:00`, monitorUntil ? `${monitorUntil}T23:59:59+09:00` : undefined,
        )
      setEmail(result)
      setStatus(cancel ? '대기 중인 이메일 일정을 취소했어요.' : '서버 이메일 알림을 예약했어요.')
    } catch (err) {
      setError(err instanceof Error ? err.message : '이메일 알림 설정을 바꾸지 못했어요.')
    } finally {
      setSaving(false)
    }
  }

  function downloadReminder(event: FormEvent) {
    event.preventDefault()
    const now = new Date()
    const payment = new Date(`${paymentTime}:00+09:00`)
    if (!(payment.getTime() > now.getTime() + 30 * 60_000)) {
      setError('현재보다 30분 넘게 남은 잔금 일시를 입력해 주세요.')
      setDownloaded(false)
      return
    }
    setError('')
    const uid = globalThis.crypto?.randomUUID?.() ?? `${now.getTime()}-${Math.random().toString(36).slice(2)}`
    const stamp = (date: Date) => date.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z')
    const calendar = [
      'BEGIN:VCALENDAR',
      'VERSION:2.0',
      'PRODID:-//Contract Risk Diagnosis//Registry Reminder//KO',
      'BEGIN:VEVENT',
      `UID:${uid}@contract-risk-diagnosis`,
      `DTSTAMP:${stamp(now)}`,
      `DTSTART:${stamp(payment)}`,
      'SUMMARY:잔금 송금 전 등기부 재확인',
      'BEGIN:VALARM',
      'TRIGGER:-PT30M',
      'ACTION:DISPLAY',
      'DESCRIPTION:최신 등기부를 확인하세요.',
      'END:VALARM',
      'END:VEVENT',
      'END:VCALENDAR',
      '',
    ].join('\r\n')
    const url = URL.createObjectURL(new Blob([calendar], { type: 'text/calendar;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'registry-recheck.ics'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    setDownloaded(true)
  }

  return (
    <form className="recheck__form" onSubmit={downloadReminder}>
      <h3>잔금(남은 보증금) 보내기 전 재확인 알림</h3>
      <label>
        잔금 예정 일시 (한국 시간)
        <input
          type="datetime-local"
          value={paymentTime}
          onChange={(event) => {
            setPaymentTime(event.target.value)
            setError('')
            setDownloaded(false)
          }}
          required
        />
      </label>
      <p>파일을 캘린더에 가져오면 잔금 30분 전 알림을 받을 수 있어요. 가져온 뒤 알림 설정을 확인하세요.</p>
      <div><button type="submit" className="btn btn--quiet">캘린더 파일 받기</button></div>
      {email?.enabled && (
        <>
          <p>서버에 지정된 시연용 수신함으로 잔금 30분 전 이메일을 보내요.</p>
          <label>
            정기 확인 종료일 (선택)
            <input type="date" value={monitorUntil} onChange={(event) => setMonitorUntil(event.target.value)} />
          </label>
          <p>종료일을 넣으면 잔금일 이후 30일마다 등기부 재확인 이메일을 보내요.</p>
          <div>
            <button type="button" className="btn btn--quiet" disabled={saving} onClick={() => void updateEmail(false)}>
              이메일 알림 예약
            </button>
            {email.pending.length > 0 && (
              <button type="button" className="btn btn--quiet" disabled={saving} onClick={() => void updateEmail(true)}>
                대기 일정 취소
              </button>
            )}
          </div>
          {email.pending.length > 0 && (
            <p>예약 {email.pending.length}건 · 다음 알림 {new Date(email.pending[0].due_at).toLocaleString('ko-KR', { timeZone: 'Asia/Seoul' })}</p>
          )}
          {status && <p role="status">{status}</p>}
        </>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
      {downloaded && <p role="status">받은 파일을 캘린더에 가져와 알림을 등록해 주세요.</p>}
    </form>
  )
}

/**
 * 잔금 직전 등에 새로 뗀 등기부를 올려 처음 분석과 비교한다 (PR #49).
 * baseId는 비교할 처음 분석 id. 재확인 결과 화면에서 다시 올려도 처음 분석과 비교한다.
 */
export function RecheckForm({ baseId }: { baseId: string }) {
  const navigate = useNavigate()
  const [registry, setRegistry] = useState<File[]>([])
  const [contract, setContract] = useState<File[]>([])
  const [sending, setSending] = useState(false)
  const [finished, setFinished] = useState(false)
  const [error, setError] = useState('')
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => abortRef.current?.abort(), [])

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (registry.length === 0) return setError('새로 뗀 등기부를 올려 주세요.')
    const fileError = checkFiles('등기부등본', registry) ?? checkFiles('임대차계약서', contract)
    if (fileError) return setError(fileError)

    setError('')
    setFinished(false)
    setSending(true)
    const controller = new AbortController()
    abortRef.current = controller
    try {
      const record = await recheckAnalysis(baseId, registry, contract, controller.signal)
      setFinished(true)
      window.setTimeout(() => navigate(`/analyses/${record.analysis_id}`, { state: record }), 400)
    } catch (err) {
      if (controller.signal.aborted) return
      setSending(false)
      setError(err instanceof Error ? err.message : '다시 확인하지 못했어요. 잠시 뒤 다시 시도해 주세요.')
    }
  }

  return (
    <section className="report__section recheck" aria-labelledby="recheck">
      <h2 id="recheck">등기부 다시 확인하기</h2>
      <p className="section-lede">
        잔금(남은 보증금)을 보내기 직전에 등기부를 새로 떼어 올리면 처음 분석과 비교해, 그 사이 근저당·가압류가 새로 생겼거나 선순위가
        늘었는지 알려 드려요. 주소·보증금은 처음 입력한 값을 그대로 써요.
      </p>
      <RecheckReminder key={baseId} baseId={baseId} />
      {sending ? (
        <ProgressSteps
          title="새 등기부로 다시 확인하고 있어요"
          steps={STEPS}
          finished={finished}
          note="사진은 글자 인식 때문에 시간이 더 걸려요."
        />
      ) : (
        <form className="recheck__form" onSubmit={submit} noValidate>
          <DropZone
            label="새로 뗀 등기부등본"
            description="PDF, 스캔본 또는 사진. 여러 장이면 쪽 순서대로 함께 골라 주세요"
            files={registry}
            onChange={setRegistry}
          />
          <DropZone
            label="임대차계약서 (전세·월세 계약서, 선택)"
            description="특약도 다시 보려면 함께 올려 주세요. 없으면 특약은 처음 분석 결과를 보세요"
            files={contract}
            onChange={setContract}
          />
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <div>
            <button type="submit" className="btn btn--primary">
              새 등기부로 비교하기
            </button>
          </div>
        </form>
      )}
    </section>
  )
}

/** 재확인 결과 화면 맨 위에 처음 분석과 비교한 내용을 보여 준다. 문장은 서버의 summary를 그대로 쓴다 */
export function RecheckResult({ baseId, comparison }: { baseId: string; comparison: RecheckComparison | null | undefined }) {
  const compared = comparison?.status === 'compared'
  // 경고(새 권리·선순위 증가·등급 악화)면 위험 색, 바뀐 것만 있으면 주의 색, 그 밖에는 회색
  const tone = compared && comparison.alert ? 'danger' : compared && comparison.changed ? 'caution' : 'hold'
  const title = !comparison
    ? '등기부 재확인 결과'
    : !compared
      ? '처음 분석과 비교하지 못했어요'
      : comparison.alert
        ? '잔금 전에 확인할 변화가 있어요'
        : comparison.changed
          ? '처음 분석과 달라진 점이 있어요'
          : '처음 분석과 달라진 점이 없어요'

  return (
    <section className={`notice notice--${tone} recheck-result`} aria-labelledby="recheck-result">
      <p className="recheck-result__label">등기부 재확인</p>
      <h2 id="recheck-result">{title}</h2>
      {comparison && comparison.summary.length > 0 ? (
        <ul>
          {comparison.summary.map((s) => (
            <li key={s}>{s}</li>
          ))}
        </ul>
      ) : (
        <p>비교 결과를 받지 못했어요. 아래 결과는 새로 올린 등기부 기준이에요.</p>
      )}
      <p className="recheck-result__link">
        <Link to={`/analyses/${baseId}`}>처음 분석 결과 보기</Link>
      </p>
    </section>
  )
}
