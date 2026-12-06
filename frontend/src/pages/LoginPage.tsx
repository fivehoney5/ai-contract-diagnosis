import { useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import { ApiError } from '../api'
import { PASSWORD_MAX, PASSWORD_MIN, USERNAME_RULE, useAuth } from '../auth/context'

type Mode = 'login' | 'signup'

/** 로그인 화면(/login)과 가입 화면(/signup). 같은 틀에 가입만 비밀번호 확인 칸이 더 있다 (PR #98) */
export function LoginPage({ mode }: { mode: Mode }) {
  const { status, expired, login, signup } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  // RequireAuth가 넘겨준 원래 화면. 로그인·가입 화면을 오가도 유지한다
  const from = (location.state as { from?: string } | null)?.from ?? '/'

  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [tried, setTried] = useState(false)

  if (status === 'in') return <Navigate to={from} replace />

  const isSignup = mode === 'signup'
  const id = username.trim()
  // 서버와 같은 규칙으로 먼저 확인한다. 서버의 입력 검증 오류(422)는 영어 문장이라 그대로 보여 주기 어렵다
  const idError = !id
    ? '아이디를 입력해 주세요.'
    : isSignup && !USERNAME_RULE.test(id)
      ? '아이디는 영문·숫자·밑줄(_)로 3~20자예요.'
      : ''
  const pwError = !password
    ? '비밀번호를 입력해 주세요.'
    : isSignup && (password.length < PASSWORD_MIN || password.length > PASSWORD_MAX)
      ? `비밀번호는 ${PASSWORD_MIN}~${PASSWORD_MAX}자예요.`
      : ''
  const confirmError = isSignup && confirm !== password ? '비밀번호가 서로 달라요.' : ''

  async function submit(e: FormEvent) {
    e.preventDefault()
    setTried(true)
    if (idError || pwError || confirmError) return
    setError('')
    setSending(true)
    try {
      await (isSignup ? signup(id, password) : login(id, password))
      navigate(from, { replace: true })
    } catch (err) {
      setSending(false)
      if (!isSignup && err instanceof ApiError && err.status === 422) {
        // 로그인에서 규칙에 안 맞는 아이디·비밀번호는 있을 수 없는 계정이라 틀린 것과 같게 안내한다
        setError('아이디 또는 비밀번호가 맞지 않아요.')
      } else {
        setError(err instanceof Error ? err.message : '처리하지 못했어요. 잠시 뒤 다시 시도해 주세요.')
      }
    }
  }

  const other = isSignup ? '/login' : '/signup'

  return (
    <div className="auth">
      <header className="page-head">
        <h1>{isSignup ? '가입하기' : '로그인'}</h1>
        <p className="lede">
          {isSignup
            ? '아이디와 비밀번호만 정하면 바로 시작할 수 있어요. 분석 결과는 내 아이디로만 볼 수 있어요.'
            : '로그인하면 내가 분석한 계약만 이력에서 볼 수 있어요.'}
        </p>
      </header>

      {expired && !isSignup && (
        <p className="notice notice--hold auth__notice" role="status">
          로그인 유지 기간이 지났거나 로그아웃되었어요. 다시 로그인해 주세요.
        </p>
      )}

      <form className="auth__form" onSubmit={submit} noValidate>
        <div className="field">
          <label htmlFor="auth-username">아이디</label>
          <input
            id="auth-username"
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            aria-invalid={tried && !!idError}
            aria-describedby="auth-username-help"
            disabled={sending}
          />
          <p id="auth-username-help" className={tried && idError ? 'field__warn' : 'field__help'}>
            {tried && idError ? idError : isSignup ? '영문·숫자·밑줄(_) 3~20자' : ''}
          </p>
        </div>

        <div className="field">
          <label htmlFor="auth-password">비밀번호</label>
          <input
            id="auth-password"
            name="password"
            type="password"
            autoComplete={isSignup ? 'new-password' : 'current-password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-invalid={tried && !!pwError}
            aria-describedby="auth-password-help"
            disabled={sending}
          />
          <p id="auth-password-help" className={tried && pwError ? 'field__warn' : 'field__help'}>
            {tried && pwError ? pwError : isSignup ? `${PASSWORD_MIN}~${PASSWORD_MAX}자` : ''}
          </p>
        </div>

        {isSignup && (
          <div className="field">
            <label htmlFor="auth-confirm">비밀번호 확인</label>
            <input
              id="auth-confirm"
              name="confirm"
              type="password"
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              aria-invalid={tried && !!confirmError}
              aria-describedby="auth-confirm-help"
              disabled={sending}
            />
            <p id="auth-confirm-help" className={tried && confirmError ? 'field__warn' : 'field__help'}>
              {tried && confirmError ? confirmError : ''}
            </p>
          </div>
        )}

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        <button type="submit" className="btn btn--primary btn--block" disabled={sending}>
          {sending ? (isSignup ? '가입하고 있어요…' : '로그인하고 있어요…') : isSignup ? '가입하고 시작하기' : '로그인'}
        </button>

        <p className="auth__switch">
          {isSignup ? '이미 아이디가 있나요?' : '아직 아이디가 없나요?'}{' '}
          <Link to={other} state={location.state} replace>
            {isSignup ? '로그인' : '가입하기'}
          </Link>
        </p>
        <p className="field__help">비밀번호 찾기는 아직 없어요. 비밀번호를 잊지 않게 적어 두세요.</p>
      </form>
    </div>
  )
}
