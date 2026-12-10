# Google Calendar 연결과 선택 일정 등록

서비스 로그인·사용자 ID 확인은 기존 `require_user`와 `optional_user`를 사용한다. Google 연결과 토큰 갱신은
`client.py`, 등록 정책은 `service.py`, 단일 프로세스의 OAuth state와 사용자별 잠금은 `state.py`에서 처리한다.
공개 조회 API와 수동 크롤러·Worker는 기존대로 동작한다.

## API와 화면 흐름

1. 상세 화면에서 선택한 일정 하나를 `POST /api/events/google-calendar`에 `{"eventIds":[101]}`로 보낸다.
2. 서비스 비로그인은 기존 `401 UNAUTHORIZED`로 로그인 화면을 열고, Google 연결 필요 시에는
   `200 {"status":"authorization_required","authorizationUrl":"..."}`로 승인 화면을 안내한다.
3. `GET /api/auth/google-calendar/callback`은 state·서비스 세션·ID Token을 확인하고 연결만 저장한다.
   등록 대상 ID를 보류하거나 콜백에서 자동 등록하지 않는다.
4. 서버 설정의 고정된 프론트 주소로 복귀한다. 프론트는 `sessionStorage`에서 선택 학과·월을 복원하고,
   사용자가 다시 추가할 때 DB의 현재 일정 정보를 Google 기본 캘린더에 복사한다.

입력은 중복 제거 전 최대 10개의 양의 정수 ID이며 bool·빈 배열·잘못된 형식은 `400 INVALID_REQUEST`다.
타 학과와 과거 일정도 허용한다. 중복 ID는 입력 순서대로 한 번 처리한다. 없는 ID는 해당 항목만
`EVENT_NOT_FOUND`다. 결과 최상위는 `success`, `partial_success`, `failed`이며 `results`를 포함한다.
성공 항목은 `eventId`, `status: success`, `htmlLink`, `alreadyAdded`, `error: null`을 반환한다.
실패 항목은 링크·alreadyAdded가 null이며 `error: {code, message}`를 반환한다.

## OAuth와 토큰

- scope는 `openid`와 `https://www.googleapis.com/auth/calendar.events.owned`다. 이메일·프로필 scope는 요청하지 않는다.
- state는 10분 동안 서버 메모리에 사용자·브라우저 세션별 최신 1건만 저장한다. 일치한 콜백의 검증·소비는
  원자적으로 처리하며 거부된 요청도 재사용할 수 없다. 서버 재시작 시 진행 중이던 승인 요청은 다시 시작해야 한다.
  이미 DB에 저장한 연결·토큰·성공 기록은 같은 DB와 DB_SECRET_KEY를 사용하면 재시작 후에도 유지된다.
- PKCE S256과 nonce를 사용하며 `google-auth`로 Google ID Token의 서명·발급자·audience·만료를 확인한다.
  nonce와 azp도 확인하고 검증된 `sub`를 `google_connection.google_account_id`로 사용한다.
- 최초 연결 계정과 다른 sub면 기존 토큰·성공 기록을 유지하고 재연결을 거절한다. 계정 전환 API는 제공하지 않는다.
- Access/Refresh Token은 기존 `DB_SECRET_KEY` 암호화 코드를 사용한다. 새 Refresh Token이 없으면 기존 값을 유지한다.
  만료 시 갱신하며 등록의 명확한 인증 실패도 갱신을 1회 시도한다. 권한 철회·갱신 불가는 계정 식별자를 유지한 채 재연결한다.
- 토큰·승인 코드·state·원본 외부 오류를 API 결과나 애플리케이션 로그에 기록하지 않는다. 운영 접근 로그에서도
  OAuth 콜백의 query string이 남지 않도록 웹 서버 설정을 맞춘다.

복귀 query는 `google_calendar=connected|denied|expired|session_expired|account_mismatch|failed`다.
임의의 클라이언트 return URL은 받지 않으며 query에 토큰·일정 정보·사용자 정보는 넣지 않는다.

## 중복·실패 처리

- 동일 서비스 사용자의 `calendar_export` 성공 기록으로만 중복을 확인하고 저장된 `html_link`를 반환한다.
  기존 등록은 `alreadyAdded: true`, 신규 성공은 false다. Google에서 사용자가 삭제해도 다시 생성하지 않는다.
- 사용자별 잠금으로 Google 호출부터 기록 저장까지 직렬화한다. 현재 단일 Flask 프로세스 범위의 동시 클릭을 막는다.
- 일부 실패가 나도 성공 항목은 유지한다. 명확한 Google 인증 실패에서 갱신이 불가능하면 해당·남은 등록을 중단하고
  `GOOGLE_AUTH_REQUIRED`로 반환한다. 일반 403을 모두 인증 실패로 취급하지 않는다.
- 호출 한도는 `GOOGLE_RATE_LIMITED`, 명확한 오류는 `GOOGLE_API_ERROR`다. 타임아웃·통신 중단·5xx 등 생성 결과가
  불명확한 경우 `GOOGLE_RESULT_UNKNOWN`을 반환하고 조회·자동 재생성을 하지 않는다.
- 성공 기록 저장만 1회 재시도한다. 두 번 모두 DB 저장에 실패해도 Google 성공과 받은 링크를 반환한다.
  이때 후속 요청의 중복 방지가 제한될 수 있다. 실패 기록용 DB 구조는 추가하지 않는다.
- 기존 연결에 sub가 없거나 기존 성공 기록에 링크가 없으면 `503 GOOGLE_DATA_MIGRATION_REQUIRED`로 중단한다.
  가짜 링크·계정 추정·Google 조회로 대체하지 않고 이행 방법을 먼저 확인한다.

시간제는 `dateTime`, 종일은 한국 날짜의 `date`로 변환한다. 이미 저장된 배타적 종료일에 하루를 더하지 않는다.
Google summary에는 일정 제목, description에는 요약과 원문 URL, location에는 값이 있는 장소만 전달한다.

## 로컬 설정과 실제 검증

사용자의 로컬 수동 검증에서 실제 Google 권한 승인, 선택 일정 등록, 성공 링크를 통한 Google Calendar 이동을 확인했다.
2026-12-10 통합 검증의 전체 백엔드 테스트는 568개 통과·2개 건너뜀이며 프론트 빌드·린트도 통과했다.
실제 계정의 거부·재연결·다른 계정 거절·토큰 갱신·세션 만료·재시작 후 중복 등록 방지는 추가 확인 대상이다.
대체 응답 테스트의 통과를 모든 실제 계정 시나리오의 완료로 표시하지 않는다. 운영 배포와 여러 프로세스의 공유 state·잠금은 후속 범위다.

Google Cloud에서 Calendar API를 활성화하고 OAuth 웹 애플리케이션 클라이언트를 준비한다. 동의 화면의 테스트
사용자에 검증할 계정을 등록하고 아래 callback 주소를 승인된 리디렉션 URI에 정확히 등록한다.
설정 파일의 실제 키를 저장소·채팅·프론트에 복사하지 않는다.

```dotenv
GOOGLE_CALENDAR_CLIENT_ID=
GOOGLE_CALENDAR_CLIENT_SECRET=
GOOGLE_CALENDAR_REDIRECT_URI=http://127.0.0.1:5000/api/auth/google-calendar/callback
GOOGLE_CALENDAR_FRONTEND_URL=http://127.0.0.1:5173/
COOKIE_SECURE=0
```

`backend/.env`에 기존 SECRET_KEY·DB_SECRET_KEY·DB_PATH와 위 설정을 넣는다. 실제 파일 내용을 확인하거나 자동
변경하지 않았다. `127.0.0.1`과 `localhost`를 섞지 않고 Flask 5000·Vite 5173을 사용한다. API와 Worker는 같은 DB를 쓴다.
`init_db()`가 기존 DB의 누락된 html_link 열을 추가한다. 초기 데이터는 기존 실행 안내대로 준비한다.

백엔드 의존성을 설치한 뒤 `backend/`에서 단일 Flask 프로세스를 실행하고 프론트는 `VITE_CALENDAR_USE_API=true`로 실행한다.
키가 없어도 앱과 공개 API는 시작하며 Google 연결 요청에만 `503 GOOGLE_NOT_CONFIGURED`를 반환한다.

실제 설정 후에는 최초 승인·거부, 동일 계정 재연결·다른 계정 거절, 종일/시간제 등록, 동일 일정 재요청,
토큰 갱신·권한 철회, 서비스 세션 만료와 선택 학과·월 복원을 확인한다. 키가 준비되기 전에는 실제 Google 요청을 보내지 않는다.

## 테스트와 후속 확장

`backend/`에서 `..\.venv\Scripts\python.exe -m pytest tests/test_google_calendar.py tests/test_google_calendar_client.py -q`로
임시 DB·대체 HTTP 응답·로컬 RSA 서명 토큰을 사용하는 테스트를 실행한다. 테스트는 실제 Google·OpenAI·SMTP를 호출하지 않는다.

연결 해제·계정 전환·양방향 동기화·Google 일정 조회/수정/삭제는 현재 범위에 없다. 향후 Google 조회로 실제 존재·삭제를 확인하고,
계정별 연결·기록을 구분하는 방향으로 확장한다. 로그아웃은 연결·성공 기록을 유지한다. 사용자 삭제 시 DB의 CASCADE가 토큰·기록을
삭제하고 기존 인증이 콜백을 차단한다. 현재 별도 탈퇴 API는 없으며 향후 같은 프로세스의 탈퇴 처리에는
`app.extensions['google_calendar'].states.forget_user(user_id)`를 연결해 남은 state도 즉시 제거한다. Google 일정은 삭제하지 않는다.
