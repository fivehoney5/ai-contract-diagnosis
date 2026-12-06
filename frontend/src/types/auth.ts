// backend/app/api/routes/auth.py 응답 형식 (PR #98)

/** GET /api/auth/me, 로그인·가입 응답의 user */
export interface User {
  user_id: string
  username: string
  created_at: string
}

/** POST /api/auth/login, POST /api/auth/signup 응답 */
export interface AuthResponse {
  user: User
  token: string
}
