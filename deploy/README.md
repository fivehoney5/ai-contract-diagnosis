# Docker 시연 환경

저장소 루트에서 실행합니다. 서버에서 공공 API와 Gemini를 사용하려면 루트의 `.env`에 필요한 키를 설정합니다. API는 Compose 내부에서 실행되고 웹 화면과 API는 동일 주소를 사용합니다. 웹은 호스트의 `127.0.0.1`에 바인딩됩니다. 시연에서는 계정을 만들어 로그인하고 가상 문서로 확인합니다. Docker가 설치된 PC에서 먼저 확인하거나, Linux VM에서 실행하고 SSH 터널로 접속할 수 있습니다.

```text
docker compose up --build --wait
docker compose ps
curl --fail http://127.0.0.1:8080/api/health
```

웹은 `http://127.0.0.1:8080`에서 엽니다. 호스트 포트는 `DEMO_PORT`로 바꿀 수 있습니다. 분석 이력과 공공 API 캐시는 `analysis-data` 볼륨에 남습니다. 프록시는 한 요청을 100MB로 제한하고 API는 기존 개별 파일 제한을 적용합니다.

## OCR과 실행 설정

첫 이미지 빌드에는 한국어 RapidOCR 모델을 내려받을 인터넷 연결이 필요합니다. 빌드가 끝나면 일반 사용자 `appuser`로 실행하는 컨테이너에서 사진·스캔 OCR을 오프라인으로 사용할 수 있습니다. 실거래가 조회와 Gemini 호출에는 별도로 네트워크 연결과 API 설정이 필요합니다.

루트 `.env`에서 `SESSION_DAYS`, `RAG_SEARCH_MODE`, `GEMINI_TIMEOUT`, `EXTERNAL_API_TIMEOUT`, `PUBLIC_API_CACHE`를 설정합니다. 기본값은 차례로 `7`, `bm25`, `5`, `10`, `on`입니다. DB와 캐시 경로는 볼륨 안에 고정됩니다. 설정 변경 후 `docker compose up --wait api`로 반영합니다. 웹은 Docker DNS에서 API 주소를 다시 조회하며 주소 변경 후 최대 5초 동안 이전 주소가 캐시될 수 있습니다.

두 서비스는 Docker 데몬이 시작될 때 자동으로 다시 실행됩니다. 직접 중지한 경우 `docker compose up --wait`로 다시 시작하세요.

## 접속과 검증

VM에서 실행하는 경우 로컬 터미널에서 다음과 같이 연결합니다. `user@vm-host`는 시연 VM 접속 정보로 바꿉니다.

```text
ssh -N -L 8080:127.0.0.1:8080 user@vm-host
```

헬스체크가 성공하면 브라우저에서 회원가입과 가상 문서 업로드, 리포트 표시, 분석 이력과 새 등기부 재확인까지 확인합니다. API 컨테이너를 재생성한 뒤 같은 계정과 분석 이력을 다시 확인합니다.

실제 이메일을 확인하려면 `.env.example`의 `REMINDER_*` 항목을 참고해 시연용 SMTP와 수신함을 설정합니다. 값은 서버의 `.env`에 보관합니다. 설정을 비워 두면 캘린더 파일을 사용할 수 있습니다.
