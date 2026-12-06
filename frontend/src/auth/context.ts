import { createContext, useContext } from 'react'
import type { User } from '../types/auth'

/**
 * checking: 저장된 토큰이 아직 유효한지 서버에 묻는 중
 * in: 로그인됨 (user가 null이면 서버에 닿지 못해 사용자 정보를 아직 모름)
 * out: 로그인 안 됨
 */
export type AuthStatus = 'checking' | 'in' | 'out'

export interface AuthState {
  status: AuthStatus
  user: User | null
  /** 로그인해 있다가 토큰이 만료·로그아웃되어 로그인 화면으로 왔으면 true */
  expired: boolean
  login: (username: string, password: string) => Promise<void>
  signup: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('useAuth는 AuthProvider 안에서만 쓸 수 있어요')
  return auth
}

// 서버 입력 검증과 같은 규칙 (backend/app/api/routes/auth.py Credentials)
export const USERNAME_RULE = /^[A-Za-z0-9_]{3,20}$/
export const PASSWORD_MIN = 8
export const PASSWORD_MAX = 64
