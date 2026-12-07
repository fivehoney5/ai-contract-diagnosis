// 화면에서 서버를 부르는 입구. backend/app/api/routes/analyses.py, auth.py, reminders.py의 API를 쓴다.
// 개발 중에는 vite.config.ts의 프록시가 /api를 FastAPI로 넘긴다.
import type { AnalysisListItem, AnalysisRecord, AnalysisRequest } from '../types/analysis'
import type { AuthResponse, User } from '../types/auth'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

// ---------- 로그인 토큰 (PR #98) ----------
// 로그인하면 받는 토큰을 모든 분석 API에 Authorization: Bearer 헤더로 보낸다.
// 새로 고침해도 로그인이 유지되게 localStorage에 둔다. 유지 기간은 서버의 SESSION_DAYS(기본 7일).
const TOKEN_KEY = 'auth_token'

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null // 저장소를 쓸 수 없는 브라우저(사생활 보호 모드 등)
  }
}

function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    // 저장하지 못하면 이번 탭에서만 로그인이 유지되지 않는다
  }
}

let onUnauthorized: (() => void) | null = null

/** 토큰이 만료·로그아웃되어 서버가 401을 주면 부를 함수. AuthProvider가 로그인 화면으로 보내려고 등록한다 */
export function setUnauthorizedHandler(handler: (() => void) | null) {
  onUnauthorized = handler
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken()
  const headers = new Headers(init?.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let res: Response
  try {
    res = await fetch(`${BASE}/api${path}`, { ...init, headers })
  } catch {
    throw new ApiError(0, '서버에 연결하지 못했어요. 서비스 서버(backend)가 켜져 있는지 확인해 주세요.')
  }
  if (!res.ok) {
    const error = new ApiError(res.status, await errorMessage(res))
    // 로그인·가입의 401은 아이디·비밀번호가 틀렸다는 뜻이라 화면에 그대로 보여 준다.
    // 그 밖의 401은 토큰이 만료·로그아웃된 것이라 토큰을 지우고 로그인 화면으로 보낸다.
    if (res.status === 401 && !path.startsWith('/auth/login') && !path.startsWith('/auth/signup')) {
      setToken(null)
      onUnauthorized?.()
    }
    throw error
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json()
    const detail = body?.detail
    if (typeof detail === 'string') return detail
    // FastAPI 입력 검증 오류(422)는 목록으로 온다
    if (Array.isArray(detail) && detail.length > 0) {
      return detail.map((d: { msg?: string }) => d.msg ?? '').filter(Boolean).join(' / ')
    }
  } catch {
    // 본문이 JSON이 아님
  }
  if (res.status === 502 || res.status === 504) {
    return '서버에 연결하지 못했어요. 서비스 서버(backend)가 켜져 있는지 확인해 주세요.'
  }
  return `요청을 처리하지 못했어요 (${res.status})`
}

export function createAnalysis(req: AnalysisRequest, signal?: AbortSignal): Promise<AnalysisRecord> {
  const form = new FormData()
  form.append('address', req.address)
  form.append('property_type', req.property_type)
  form.append('deposit', String(req.deposit))
  if (req.area_m2 !== undefined) form.append('area_m2', String(req.area_m2))
  if (req.dong_nm) form.append('dong_nm', req.dong_nm)
  if (req.ho_nm) form.append('ho_nm', req.ho_nm)
  if (req.other_tenant_deposits !== undefined) form.append('other_tenant_deposits', String(req.other_tenant_deposits))
  req.registry_files.forEach((f) => form.append('registry_file', f))
  req.contract_files.forEach((f) => form.append('contract_files', f))
  return request<AnalysisRecord>('/analyses', { method: 'POST', body: form, signal })
}

/** 새로 뗀 등기부로 다시 분석하고 처음 분석과 비교한다. 주소·보증금 등은 서버가 처음 분석 값을 그대로 쓴다 */
export function recheckAnalysis(
  id: string,
  registryFiles: File[],
  contractFiles: File[],
  signal?: AbortSignal,
): Promise<AnalysisRecord> {
  const form = new FormData()
  registryFiles.forEach((f) => form.append('registry_file', f))
  contractFiles.forEach((f) => form.append('contract_files', f))
  return request<AnalysisRecord>(`/analyses/${encodeURIComponent(id)}/recheck`, { method: 'POST', body: form, signal })
}

export function getAnalysis(id: string): Promise<AnalysisRecord> {
  return request<AnalysisRecord>(`/analyses/${encodeURIComponent(id)}`)
}

export function listAnalyses(limit = 50): Promise<AnalysisListItem[]> {
  return request<AnalysisListItem[]>(`/analyses?limit=${limit}`)
}

// ---------- 로그인 API (backend/app/api/routes/auth.py) ----------

/** 가입하고 바로 로그인한다. 아이디가 이미 있으면 409 */
export async function signup(username: string, password: string): Promise<User> {
  const r = await request<AuthResponse>('/auth/signup', jsonPost({ username, password }))
  setToken(r.token)
  return r.user
}

/** 아이디·비밀번호가 맞지 않으면 401 "아이디 또는 비밀번호가 맞지 않아요." */
export async function login(username: string, password: string): Promise<User> {
  const r = await request<AuthResponse>('/auth/login', jsonPost({ username, password }))
  setToken(r.token)
  return r.user
}

/** 지금 토큰만 끝낸다. 서버에 닿지 못해도 이 브라우저에서는 로그아웃한다 */
export async function logout(): Promise<void> {
  try {
    if (getToken()) await request<void>('/auth/logout', { method: 'POST' })
  } catch {
    // 이미 만료된 토큰이거나 서버가 꺼져 있어도 아래에서 토큰을 지운다
  } finally {
    setToken(null)
  }
}

/** 저장된 토큰의 사용자. 토큰이 없거나 만료면 401 */
export function getMe(): Promise<User> {
  return request<User>('/auth/me')
}

function jsonPost(body: unknown): RequestInit {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

type RegistryReminders = {
  enabled: boolean
  pending: { due_at: string; kind: 'payment' | 'periodic' }[]
}

export function getRegistryReminders(id: string, signal?: AbortSignal) {
  return request<RegistryReminders>(`/analyses/${encodeURIComponent(id)}/reminders`, { signal })
}

export function scheduleRegistryReminders(id: string, paymentAt: string, monitorUntil?: string) {
  return request<RegistryReminders>(`/analyses/${encodeURIComponent(id)}/reminders`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ payment_at: paymentAt, monitor_until: monitorUntil }),
  })
}

export function cancelRegistryReminders(id: string) {
  return request<RegistryReminders>(`/analyses/${encodeURIComponent(id)}/reminders`, { method: 'DELETE' })
}
