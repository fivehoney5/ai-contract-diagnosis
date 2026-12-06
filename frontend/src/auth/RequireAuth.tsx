import { Navigate, Outlet, useLocation } from 'react-router'
import { useAuth } from './context'

/** 로그인해야 볼 수 있는 화면. 로그인 안 했으면 로그인 화면으로 보내고, 로그인 뒤 원래 화면으로 돌아오게 한다 */
export function RequireAuth() {
  const { status } = useAuth()
  const location = useLocation()

  if (status === 'checking') {
    return (
      <div className="narrow empty" aria-busy="true">
        <p>로그인 정보를 확인하고 있어요…</p>
      </div>
    )
  }
  if (status === 'out') {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />
  }
  return <Outlet />
}
