import { Route, Routes } from 'react-router'
import { RequireAuth } from './auth/RequireAuth'
import { Layout } from './components/Layout'
import { HistoryPage } from './pages/HistoryPage'
import { LoginPage } from './pages/LoginPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { ReportPage } from './pages/ReportPage'
import { UploadPage } from './pages/UploadPage'

// 화면은 서버(backend/)에 구현된 API만큼만 만든다:
//   POST /api/analyses → 새 분석,  GET /api/analyses/{id} → 리포트,  GET /api/analyses → 분석 이력
//   POST /api/auth/login·signup → 로그인·가입 (PR #98). 분석 API는 모두 로그인이 필요하다
export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="login" element={<LoginPage mode="login" />} />
        <Route path="signup" element={<LoginPage mode="signup" />} />
        <Route element={<RequireAuth />}>
          <Route index element={<UploadPage />} />
          <Route path="analyses/:id" element={<ReportPage />} />
          <Route path="history" element={<HistoryPage />} />
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}
