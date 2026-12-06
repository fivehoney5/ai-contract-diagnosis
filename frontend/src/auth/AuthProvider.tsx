import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import * as api from '../api'
import type { User } from '../types/auth'
import { AuthContext, type AuthState, type AuthStatus } from './context'

/**
 * 로그인 상태를 앱 전체에 나눠 준다 (PR #98 간단 로그인).
 * 처음 열 때 저장된 토큰이 있으면 GET /api/auth/me로 아직 유효한지 확인한다.
 * 어느 API든 401을 받으면(토큰 만료·로그아웃) 로그아웃 상태로 바꾸고, RequireAuth가 로그인 화면으로 보낸다.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>(() => (api.getToken() ? 'checking' : 'out'))
  const [user, setUser] = useState<User | null>(null)
  const [expired, setExpired] = useState(false)
  const statusRef = useRef(status)
  useEffect(() => {
    statusRef.current = status
  }, [status])

  useEffect(() => {
    api.setUnauthorizedHandler(() => {
      // 로그인해 있던 중에 끊겼을 때만 「다시 로그인해 주세요」 안내를 띄운다
      if (statusRef.current === 'in') setExpired(true)
      setUser(null)
      setStatus('out')
    })
    return () => api.setUnauthorizedHandler(null)
  }, [])

  useEffect(() => {
    if (!api.getToken()) return
    let alive = true
    api
      .getMe()
      .then((me) => {
        if (!alive) return
        setUser(me)
        setStatus('in')
      })
      .catch((e: unknown) => {
        if (!alive) return
        // 401이면 위 handler가 이미 out으로 바꿨다. 서버에 닿지 못했으면 토큰을 믿고 들어가
        // 각 화면이 연결 오류를 보여 주게 한다 (서버가 잠깐 꺼졌다고 로그아웃시키지 않는다)
        if (!(e instanceof api.ApiError && e.status === 401)) setStatus('in')
      })
    return () => {
      alive = false
    }
  }, [])

  const login = useCallback(async (username: string, password: string) => {
    const me = await api.login(username, password)
    setUser(me)
    setExpired(false)
    setStatus('in')
  }, [])

  const signup = useCallback(async (username: string, password: string) => {
    const me = await api.signup(username, password)
    setUser(me)
    setExpired(false)
    setStatus('in')
  }, [])

  const logout = useCallback(async () => {
    await api.logout()
    setUser(null)
    setExpired(false)
    setStatus('out')
  }, [])

  const value = useMemo<AuthState>(
    () => ({ status, user, expired, login, signup, logout }),
    [status, user, expired, login, signup, logout],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
