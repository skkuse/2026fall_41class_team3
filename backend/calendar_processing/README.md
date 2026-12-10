# 수동 크롤링 결과를 캘린더 일정으로 저장

현재 실행 흐름은 `수동 크롤링 스크립트 → JSON/JSONL 파일 → 일회성 Worker → Agent 추출·검증 → DB 저장`이다.
파일을 끝까지 처리하면 종료하며 작업 큐나 상시 실행 서버는 필요 없다. `crawler`는 공개 웹페이지를 수집하고,
`worker`는 만들어진 파일을 분석·저장한다. 캘린더 조회 API는 별도 Flask 프로세스에서 같은 DB를 읽는다.

## 수동 크롤링 실행

저장소 루트에서 `.venv\Scripts\python.exe -m pip install -r backend/requirements.txt`로 의존성을 설치한다.
아래 명령은 `backend/`에서 실행하며 DB 파일이나 OpenAI API 키 없이 사용할 수 있다.

```powershell
# 먼저 소프트웨어학과 게시판만 수집
..\.venv\Scripts\python.exe -m calendar_processing.crawler --board-id 58 --output '../crawl-output/cse.jsonl'
# 코드에 등록된 전체 68개 게시판 수집
..\.venv\Scripts\python.exe -m calendar_processing.crawler --output '../crawl-output/all.jsonl'
```

- 고정 공지를 제외한 **일반 게시글 최신 30개**를 게시판 목록 순서대로 고른다. 필요한 경우 다음 페이지도 읽는다.
  고정 여부는 게시판의 고정 표시·행 구조로 판별하며 제목에 `[공지]`가 있다는 이유만으로 제외하지 않는다.
  일반 글이 30개 미만이면 있는 글만 수집하고 `exhausted`로 표시한다.
- URL은 `BOARD_MAPPING`의 `list_url`을 사용한다. 접속할 때 DB·엑셀을 다시 읽지 않는다.
- 제목과 문단·줄바꿈을 보존한 본문, 본문 이미지 배열을 Worker 입력 형식의 UTF-8 JSONL로 저장한다.
  PDF/HWP 등 첨부파일의 내용은 읽지 않는다. 이미지 배열은 등장 순서를 유지하며 중복 URL을 제거한다.
- 본문이 없거나 이미지만 있는 글, 상세 접속 오류는 보고서에 남긴다. 최신 30개 밖의 오래된 글로 대체하지 않는다.
  이미지 다운로드 실패는 해당 위치를 빈 `contentType`·`dataBase64` 객체로 유지한다. Worker는 첫 이미지가
  실패하면 이미지 없이 일정을 저장하며 두 번째 이미지를 대표 이미지로 바꾸지 않는다.
- 원본의 `articleNo`, `wr_id`, `num`, `uid`, `idx`를 `noticeId`로 사용한다. 매번 바뀌는 `itemId` 링크를 제공하는
  통합게시판과 Webflow 게시판에서는 화면의 게시글 번호를 사용한다. 원본 사이트가 글 삭제 등으로 표시 번호를
  다시 매기면 기존 중복 판별이 달라질 수 있으므로 해당 게시판의 식별 정책을 재확인해야 한다.
- 접속 차단·로그인 요구를 우회하지 않는다. 오류가 있는 게시판은 기록하고 다음 게시판을 계속 수집한다.
  기본 요청 간격은 0.3초, 요청 제한 시간은 15초다. 자동 재시도나 주기 실행은 하지 않는다.
- `--limit 1`로 소량 점검하거나 `--board-id 58 60`처럼 대상을 지정할 수 있다. 최대 수집량은 30개다.
  `--timeout`, `--delay`, `--max-pages`로 접속·페이지 제한을 조절한다.
- 결과와 같은 이름의 `.report.json`에 게시판별 선택·저장·고정 제외 개수, 읽은 페이지 수와 오류를 기록한다.
  정상 종료는 0, 일부 또는 전체 실패는 1, 사용자 중단은 130이다. 기존 파일은 덮어쓰지 않는다.

수집한 파일은 아래의 Worker 명령에 별도로 전달한다. **수집 명령 자체는 Agent 호출과 일정 DB 저장을 하지 않는다.**

## 실행 준비

`backend/requirements.txt`를 설치하고 기존 DB 파일과 API·Worker가 공유할 이미지 폴더를 지정한다.
이 프로그램은 스키마와 초기 데이터를 생성하거나 변경하지 않는다. DB가 없으면 `DB_FILE_NOT_FOUND`로 종료한다.
로컬 개발 DB는 DB 담당자가 제공한 스키마·초기 데이터를 사용해 직접 준비할 수 있다. 실제 환경 파일의 비밀값을 문서에 복사하지 않는다.

새 환경에서는 아래처럼 `DB_PATH`를 먼저 지정한 후 초기 데이터를 등록한다. `db.seed_data`만 실행할 때 `.env` 자동 로딩에 의존하지 않는다.

```powershell
$env:DB_PATH = '../data/app.db'
$env:CALENDAR_IMAGE_DIR = '../data/calendar-images'
..\.venv\Scripts\python.exe -m db.seed_data
```

이 명령은 제공된 초기 데이터와 기존 행을 맞추며 DB에 없는 ID는 추가한다. 최신 `init_db()`는 기존 DB에 없는
`calendar_export.html_link`도 추가한다. 그 밖의 스키마 변경이나 기존 사용자 참조 변경은 DB 담당자와 별도로 맞춘다.

PowerShell에서 `backend/`를 작업 디렉터리로 실행한다. DB 경로의 상대 위치도 이 디렉터리 기준이다.
`.env`가 있으면 읽으며 환경변수 또는 CLI 옵션으로 경로를 지정할 수 있다.

```powershell
$env:DB_PATH = '../data/app.db'
$env:CALENDAR_IMAGE_DIR = '../data/calendar-images'
# OPENAI_API_KEY는 로컬 환경 또는 .env에 설정한다.
```

## 게시판과 학과 확인

```powershell
..\.venv\Scripts\python.exe -m calendar_processing.worker --list-boards
```

이 명령은 `board_mapping.py`의 `BOARD_MAPPING`을 JSON으로 출력한다. DB 파일·DB 연결·API 키·이미지 폴더 설정이 필요 없다.
실행 시 DB나 엑셀을 읽지 않고, 들어온 boardId로 메모리의 매핑을 찾아 사용한다.

- 2026-12-03에 제공 DB 초기 데이터와 `공지사항 주소.xlsx`를 대조해 게시판 ID·학과 ID·학과명·주소 68건을 코드에 저장했다.
  일반 게시판은 확인 당시 활성 DEPT 게시판과 선택 가능한 학과를 기준으로 했다. 선택 제외 중간 학부와 비활성 게시판은 포함하지 않았다.
- 같은 학과의 여러 게시판은 같은 학과 ID로 연결한다. 학과명은 Agent 입력, 학과 ID는 일정 저장 시 소속 연결에 사용한다.
- 학부대학 공통 게시판 3은 일정 한 건을 인문과학·사회과학·자연과학·공학·자유전공계열에 연결한다.
  다른 학교·단과대학 공통 게시판은 제외한다.
- 예: `58 → [50]` 소프트웨어학과, `60 → [73]` 데이터사이언스융합전공, `3 → [1, 2, 3, 4, 5]` 학부대학 공통 게시판.
- DB의 소속·게시판 ID나 명칭·수집 대상이 변경되면 이 코드 매핑도 확인 후 수정해야 한다. 변경된 DB 값을 자동으로 다시 읽지 않는다.
  매핑 대조 테스트가 제공 초기 데이터와 코드의 불일치를 확인한다.
- 중복 공지 확인과 일정·학과 연결 저장에는 DB를 사용한다. 기존 게시판 외래 키와 저장 트랜잭션은 유지한다.

수집 범위는 엑셀에 정리된 대상 게시판별 고정 공지를 제외한 일반 게시글 최신 30개다. 이는 수동 크롤링 스크립트의 수집 기준이다.
현재 Worker는 전달받은 파일 전체를 처리하며 게시글 수를 30개로 자르거나 웹사이트에 접속하지 않는다.

## 크롤러 결과 필드

JSON은 게시글 객체 한 건 또는 게시글 배열, JSONL은 한 줄당 게시글 한 건이다. 파일 인코딩은 UTF-8이며 BOM도 허용한다.

| 필드 | 형식과 의미 |
|---|---|
| boardId | **양의 정수**. `--list-boards`에서 확인한 실제 `board.board_id`. 문자열·학과 ID·게시판 URL은 허용하지 않는다. |
| noticeId | 비어 있지 않은 문자열. 원본 게시글 번호이며 앞자리 0을 보존한다. |
| title | 원본 공지 제목. `notice_title`에 그대로 저장한다. |
| content | 공지 본문 전체. 비어 있으면 제외하며 원문 본문은 DB에 저장하지 않는다. |
| sourceUrl | 유효한 HTTP/HTTPS 원문 링크. |
| images | 선택적인 배열. 각 항목은 `contentType`, `dataBase64`를 포함한다. 없으면 생략하거나 빈 배열. |

형식 예시이며 실제 공지로 사용하는 데이터는 아니다.

```json
[
  {
    "boardId": 58,
    "noticeId": "000123",
    "title": "크롤러가 수집한 공지 제목",
    "content": "크롤러가 수집한 공지 본문 전체",
    "sourceUrl": "https://example.edu/notices/123",
    "images": []
  }
]
```

크롤링 스크립트에서는 `Path('posts.json').write_text(json.dumps(posts, ensure_ascii=False), encoding='utf-8')`
처럼 저장한다. 게시글에 `departmentId`를 넣을 필요가 없다. Worker가 코드의 고정 게시판 매핑에서 소속을 얻는다.

## 파일 처리

```powershell
..\.venv\Scripts\python.exe -m calendar_processing.worker --input 'C:\crawl-output\posts.json'
..\.venv\Scripts\python.exe -m calendar_processing.worker --input 'C:\crawl-output\posts.jsonl'
```

`--db-path`, `--image-dir` 옵션으로 환경변수를 덮어쓸 수 있다. `.jsonl`과 `.ndjson`은 줄 단위로 읽고,
그 외 파일은 JSON으로 읽는다. JSONL 표준 입력을 직접 전달하려면 `--stdin`을 사용하고 EOF로 종료한다.
모델 기본값은 `gpt-5`, 제한 시간은 120초다. `--model` 또는 `OPENAI_CALENDAR_MODEL`, `--timeout`으로 조절한다.
실제 분석 실행에는 유효한 OpenAI API 키와 네트워크가 필요하다.

처리 순서는 입력 검증 → 코드 매핑 확인 → `board_id + notice_id` 기저장 확인 → 추출 1회 → 후보가 있으면 검증 1회
→ 중복·탈락 후보 제외 → 날짜·배타적 종료 보정과 UTC 변환 → 첫 이미지 저장 → 일정·전체 학과 연결의 단일 트랜잭션 저장이다.
학부대학 공통 일정은 일정 한 행을 다섯 계열에 연결한다. JSON 구문이 깨진 파일은 분석 전에 중단하며,
JSONL의 잘못된 한 줄이나 개별 게시글의 실패는 기록한 뒤 다음 게시글을 처리한다.

- 이미 저장된 공지는 Agent 호출 전에 건너뛴다. 실패·제외되어 일정이 없는 공지는 파일을 다시 실행하면 재처리될 수 있다.
- Agent는 짧은 일정 제목·요약·기간·종류 등을 추출한다. 이미지·첨부파일을 Agent에 전달하지 않는다.
- 같은 프로그램의 신청·승인·납부·운영·보고서 제출은 대표 일정 하나로 묶는다. 신청 안내는 신청 기간,
  행사 안내는 개최 기간, 제출 안내는 제출 기간처럼 공지의 주된 목적을 대표 날짜로 사용한다.
  부수 절차와 각 기한은 요약에 남기며 전체 절차의 첫날~마지막 날로 대표 기간을 늘리지 않는다.
  대표 날짜를 원문에서 확인하지 못하면 추측하거나 다른 절차 날짜로 대체하지 않고 제외한다.
  한 공지의 서로 독립적인 프로그램·행사는 각각 대표 일정 하나씩 허용한다. 다른 공지 간 중복 통합은 하지 않는다.
- 날짜만 있는 종료값은 다음 날 한국 자정으로 보정한다. 종료 정보가 없으면 시작일 다음 날 한국 자정과 안내를 추가한다.
- 시작 날짜만 있고 종료 시각이 있으면 `isAllDay=false`로 한국 시간 시작일 00시부터 종료 시각까지 저장한다.
  실제 일정 하나를 종일 구간·마감이나 운영 날짜별로 나누지 않는다. 여러 날 동안 매일 09~17시에 운영하면
  첫날 09시부터 마지막 날 17시까지 한 연속 기간을 저장하고 실제 일별 운영시간은 요약에 보존한다.
  날짜만 있는 종일 기간은 기존 배타적 종료 규칙으로 한 건을 저장한다.
- 저장할 일정이 있는 공지의 첫 이미지 한 장만 저장하고 모든 정상 후보가 공유한다. PNG/JPEG/GIF/WebP를 지원한다.
  이미지 저장 실패는 `image_path = NULL`로 처리하며 DB 저장 오류는 전체 롤백하고 생성한 이미지를 정리한다.
- 단일 Worker만 실행한다. 자동 재시도·큐 재등록·명시적 ACK는 구현하지 않는다.

### 같은 파일 재실행과 새 기준 재추출

Worker 명령은 DB를 초기화하지 않는다. 파일을 처음부터 읽으면서 일정이 저장된 `board_id + notice_id`는
Agent 호출 전에 건너뛴다. 기존에 제외·실패하여 저장된 일정이 없는 공지는 다시 분석할 수 있다.
추출 기준을 바꾼 뒤 기존 공지도 다시 추출하려면 Worker를 종료하고 DB를 백업한 뒤 대상 일정 데이터를 정리해야 한다.
사용자·학과·게시판 등 공통 DB 전체를 삭제할 필요는 없다. 기존 이미지 파일도 자동 삭제하지 않는다.
초기화 후에는 같은 입력 파일로 Worker를 실행한다. 첫 저장 이후 화면에 보유한 데이터는 새로고침해서 조회한다.

```powershell
..\.venv\Scripts\python.exe -m calendar_processing.worker --input ../crawl-output/selected-faculties-20261209-01.jsonl
```

이 파일은 해당 로컬 실행에서 선택한 학과 게시판 30개의 공지 740건이며 저장소에 배포되는 예시 파일은 아니다.
각 개발자는 자신의 크롤링 결과 파일 경로를 지정한다. 실제 실행에는 OpenAI API 사용료가 발생한다.

## 결과와 오류

공지별 JSON 로그는 표준 오류로, 마지막 배치 집계는 표준 출력으로 내보낸다. 로그에는 본문·evidence·모델 원문·비밀키를 기록하지 않는다.

- `COMPLETED`: 정상 일정 저장 완료. 중복 후보만 정리한 경우도 포함한다.
- `PARTIAL`: 일부 후보 탈락 후 나머지 저장.
- `EXCLUDED`: 잘못된 입력, 매핑되지 않은 게시판, 기저장 공지 또는 추출 일정 없음.
- `FAILED`: 모델 호출·응답 구조·DB 오류 또는 모든 후보 검증 탈락.

집계에는 `processedCount`와 상태별 개수가 담긴 `statuses`를 포함한다. FAILED가 한 건이라도 있으면 종료 코드 1,
그 외 정상 입력 종료는 0, 사용자 중단은 130이다. 실패가 있어도 뒤의 게시글은 계속 처리한다.

## API에서 확인

Flask와 Worker에 **동일한 DB_PATH와 CALENDAR_IMAGE_DIR**를 설정한다. 공통 앱은 `flask --app app run`으로,
캘린더만 확인하는 로컬 앱은 `flask --app calendar_app:create_app run --port 5001`로 실행한다.
다음 조회 요청부터 새 일정이 보인다. 프론트가 이미 캐싱한 데이터의 갱신 시점은 기존 조회 계약을 따른다.

`GET /api/departments/50/events?month=2026-12` 등으로 조회하고 응답의 `imageUrl`로 이미지를 읽는다.
Worker는 기존 채팅 `agent.run_agent`와 독립적인 캘린더 Agent를 사용한다.

## 테스트

저장소 루트에서 `.venv\Scripts\python.exe -m pytest backend/tests -q`로 실행한다.
테스트는 임시 DB와 제공 초기 데이터, 대체 GPT HTTP 응답을 사용한다. JSON/JSONL/표준 입력을 별도 Worker 프로세스에서
처리하고 API 프로세스로 일정·이미지·공통 계열 연결·중복 생략을 확인한다. 수집 테스트는 고정 공지 제외,
다음 페이지 이동, 최신 30개 제한, 게시판별 HTML 구조, 이미지 순서, 오류 후 계속 처리와 Worker 전달을 검증한다.
실제 GPT 표본 평가와 로컬 DB·FE 연동 확인 결과, 전체 일괄 처리와 구분한 범위·제약은 `SPEC_REVIEW.md`에 기록한다.

## 공지 원문 DB 적재와의 구분

현재 흐름은 `calendar_processing.crawler → JSONL → calendar_processing.worker → schedule`이다.
DB 담당자의 `scripts.load_notices`는 원문을 `notice`·`notice_posting` 등에 저장하는 별도 흐름이며 캘린더의 선행 실행 조건이 아니다.
현재 Worker의 `noticeId`에는 DB 내부 `notice.notice_id`가 아니라 원본 게시판의 글 번호를 넣는다.
수집 본문·전체 이미지 배열은 로컬 JSONL에 남지만 일정 DB에는 요약·원문 URL·첫 이미지 경로를 저장한다.

## 실제 프론트에서 확인

PR #5의 `feat/calendar-backend`는 최신 `llm/feat_chat`과 캘린더 통합 브랜치를 병합한 상태다.
기존 프론트·채팅 기능을 유지하고 수동 크롤러·Worker와 상대 이미지 URL 처리를 함께 제공한다.
`frontend/`에서 `npm.cmd ci`로 패키지를 설치하고 별도 터미널로 실행한다.

```powershell
# backend/ 터미널
..\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 5000 --no-reload
```

```powershell
# frontend/ 터미널
$env:VITE_CALENDAR_USE_API = 'true'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

`http://127.0.0.1:5173/`에서 학과 일정 → 소프트웨어융합대학 → 소프트웨어학과를 선택한다.
실제 API 모드는 DB에서 받은 sourceUrl·imageUrl을 사용한다. 기본 예시 모드에는 두 값이 null이어서 원문 버튼·이미지가 나오지 않는다.
Vite는 `/api`를 5000번 백엔드로 전달하며 상대 이미지 URL은 현재 출처를 기준으로 해석한다.
현재 조회 학과의 5개월 데이터를 화면 메모리에 유지하고 월 이동 시 재요청하지 않는다. 프론트가 DB 파일에 직접 접근하지 않는다.
서버 실행 메시지의 개발 서버 WARNING은 로컬 실행 오류가 아니다. 포트 사용 중 오류가 있으면 기존 실행을 확인한 뒤 해당 서버를 종료하거나 포트를 맞춘다.

## 검증 범위

2026-12-05 관련 테스트는 캘린더·저장 계약 142개와 DB 적재 스크립트·로그인·모델/스키마·DB 함수 21개가 통과했다.
전체 저장소의 모든 테스트가 통과했다는 의미는 아니다. 실제 OpenAI를 호출하지 않는 테스트이며 다음처럼 선택 실행할 수 있다.

```powershell
# backend/에서
$calendarTests = @(Get-ChildItem tests/test_calendar*.py | ForEach-Object { $_.FullName })
..\.venv\Scripts\python.exe -m pytest @calendarTests tests/test_schedules.py -q
..\.venv\Scripts\python.exe -m pytest tests/test_load_scripts.py tests/test_login_db.py tests/test_models_match_schema.py tests/test_db_functions.py -q
```

DB 적재 스크립트 테스트는 최신 DB 변경을 포함한 통합 브랜치에서도 제공된다. 실제 API 키 없이도 실행한다.

2026-12-08 통합 검증에서는 `backend/`에서 `..\.venv\Scripts\python.exe -m pytest tests -q`를 실행해
510개가 통과하고 실제 Kakao 호출 테스트 2개가 건너뛰어졌다. 프론트 `npm.cmd run build`와
`npm.cmd run lint`도 통과했다. 기존 DB 복사본으로 학과 선택·일정 상세·대표 이미지 로딩을 확인했으며,
월 이동 중 추가 조회 없이 보유 범위 밖 안내가 표시됐다. 원본 DB와 실제 외부 API는 변경하지 않았다.

Google Calendar는 `feat/google-calendar`에서 구현한 뒤 `feat/calendar-backend`에 반영해 PR #5에 함께 제출한다.
2026-12-10 전체 백엔드 검증은 568개 통과·2개 건너뜀이며 프론트 빌드·린트도 통과했다.
사용자의 실제 Google 승인·선택 일정 등록·성공 링크 이동 확인과 남은 계정 시나리오는 [Google 연동 안내](../google_calendar/README.md)에 기록했다.
