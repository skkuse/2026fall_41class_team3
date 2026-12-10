# 캘린더 일정 공유 데이터

일정 417개, 일정–학과 연결 417개, 이미지 44개입니다. 이미 추출한 일정이므로 Agent 호출, 크롤링, API 키가 필요 없습니다.

## 포함 파일

- `calendar.json`: schedule 데이터, schedule_department 연결, 호환성 확인용 공개 학과·게시판 정보
- `images/events/`: 일정에서 실제 참조하는 이미지
- `manifest.json`: 데이터·이미지 SHA-256 및 건수
- `import_calendar.py`: Python 3.11 이상, 표준 라이브러리만 사용하는 가져오기 프로그램

사용자, 로그인 인증 코드, Google 연결·토큰, Google 등록 기록, 대화 내역, .env, 원본 app.db는 포함하지 않습니다. 학과·게시판 정보는 비교에만 쓰며 기존 초기 데이터를 변경하거나 추가하지 않습니다.

## 가져오기

1. 최신 캘린더 백엔드 코드와 학과·게시판 초기 데이터가 있는 본인 DB를 준비합니다. 이 프로그램은 DB를 새로 초기화하거나 초기 데이터를 넣지 않습니다.
2. ZIP을 풀어 나온 `calendar-share` 폴더를 저장소 루트에 둡니다. `backend`, `frontend`, `data`, `calendar-share`가 같은 위치에 있게 합니다.
3. 백엔드 서버와 일정 추출 Worker를 종료합니다. PowerShell에서 저장소 루트로 이동합니다.
4. 먼저 확인 명령을 실행합니다. 이 단계는 DB, 이미지, 백업 파일을 생성·변경하지 않습니다.

```powershell
backend\.venv\Scripts\python.exe .\calendar-share\import_calendar.py --db .\data\app.db --image-dir .\data\calendar-images --check
```

5. 결과의 `wouldImport` 건수를 확인한 뒤 실제 가져오기를 실행합니다.

```powershell
backend\.venv\Scripts\python.exe .\calendar-share\import_calendar.py --db .\data\app.db --image-dir .\data\calendar-images
```

`--db`와 `--image-dir`은 본인 백엔드의 DB_PATH, CALENDAR_IMAGE_DIR이 가리키는 실제 위치로 맞춥니다. 위 경로는 저장소 루트에서 실행하는 경우입니다. 프로그램은 .env를 읽지 않습니다. 가상환경 폴더가 다르면 Python 실행 파일 경로만 바꿉니다. Python 3.11 이상이 설치되어 있으면 `python`으로도 실행할 수 있습니다.

6. 완료 후 백엔드·프론트엔드를 실행해서 학과 캘린더를 확인합니다. 일정은 2026-12-10에 내보낸 데이터이며 화면이 조회하는 월 범위 밖의 일정은 표시되지 않을 수 있습니다.

## 동작 및 충돌 처리

- 가져오기 전 DB 전체를 SQLite backup API로 같은 폴더의 `app.db.before-calendar-시간-고유값.bak`에 백업합니다. 이 백업은 받는 사람의 DB이므로 그 사람의 사용자·연결 정보가 포함될 수 있습니다. 백업은 외부 공유 대상이 아닙니다.
- 일정 ID는 받는 DB에서 새로 발급하고 학과 연결도 새 ID로 저장합니다. 기존 일정 ID와 충돌하지 않습니다.
- 학과 ID·이름·캠퍼스·단과대학 이름, 게시판 ID·이름·URL·소속 매핑이 다르면 중단합니다. 임의로 다른 학과에 연결하지 않습니다. 오류를 무시하거나 검증을 제거하지 말고 초기 데이터 버전을 맞춰주세요.
- 같은 `board_id + notice_id`의 일정이 이미 하나라도 있으면 그 공지의 일정을 전부 건너뜁니다. 한 공지에서 나온 여러 일정은 함께 가져옵니다. 기존 공지의 일정을 수정·보충하는 기능은 없습니다.
- 기존 이미지의 상대 경로와 내용이 같으면 재사용합니다. 같은 경로의 내용이 다르면 덮어쓰지 않고 중단합니다.
- 새 일정과 학과 연결은 한 트랜잭션으로 저장합니다. 정상적으로 처리할 수 있는 오류가 발생하면 DB를 롤백하고 이번에 새로 복사한 이미지를 제거합니다. 기존 일정·사용자·대화·Google 연결은 변경하지 않습니다.
- 실행 중 강제 종료나 전원 차단 시에는 사용하지 않는 이미지가 남을 수 있습니다. DB와 파일시스템을 하나의 원자적 트랜잭션으로 묶지는 않습니다.
- 재실행 시 이미 들어간 공지는 건너뜁니다. `skippedNotices`는 건너뛴 공지 수, `skippedSchedules`는 해당 일정 수입니다. 수정 반영이나 중복된 기존 일정을 정리하는 명령은 아닙니다.
- `imported`는 추가한 일정 수, `departmentLinks`는 추가한 연결 수, `copiedImages`는 새로 복사한 이미지 수, `backup`은 백업 경로입니다.

ZIP의 SHA-256 검사는 전달 중 누락·손상을 확인하기 위한 것이며 전자서명은 아닙니다. 전달받은 신뢰 가능한 원본 묶음을 사용하세요.
