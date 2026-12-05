# backend/db

SQLite(원본) + SQLAlchemy 2.0 ORM. 다른 파트는 아래 함수만 부르고 SQL·ORM 객체를 직접 다루지 않는다. 함수는 dict(또는 dict 목록)를 돌려준다.

## 준비

```bash
pip install -r backend/requirements.txt          # 벡터 검색용 chromadb, langchain-openai 포함
export DB_PATH=data/app.db                      # 기본값 data/app.db
export DB_SECRET_KEY=$(python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())")
```

```python
from db import get_engine, init_db      # backend/ 기준 import
init_db(get_engine())        # 빈 DB면 schema.sql 실행, 이미 있으면 그대로
```

```bash
cd backend && python -m db.seed_data   # 단과대학·학과·게시판·관심사 넣기 (프로토타입, 이미 있으면 건너뜀)
```

- 소속 ID 목록은 `seed/department_ids.md`. 전공은 학과로 따로 있고(73~78), 전공으로 나뉘는 학부(글로벌융합학부 51, 응용AI융합학부 70)는 `is_selectable = 0`이라 선택 목록에서만 빠진다 (행은 유지).
- `seed_data`는 같은 id끼리 맞춘다(추가·갱신만, 삭제 없음). seed가 바뀌면 다시 돌리면 된다. 단 테이블 열이 바뀐 경우(예: 11-22 `department.is_selectable`)는 개발용 DB 파일을 지우고 새로 만든다.
- 참조 데이터는 `seed/prototype_reference.json`이다. 이서영 님 `공지사항 주소.xlsx`(11/17)에서 만든 **프로토타입**이라 캠퍼스는 추정값이고 `parser_type`은 `TBD`다. 크롤링해 본 뒤 공지·알림 파트와 확정한다. 학과 id는 이 파일이 정하고 FE 드롭다운도 같은 id를 쓴다.
### 데모용 데이터 적재 (`backend/scripts/`, 12-05)

```bash
cd backend
python -m scripts.load_regulations            # 규정 샘플(학칙, 학칙시행세칙) 적재 + 청킹. 다시 돌려도 중복 없음
                                              # OPENAI_API_KEY가 있으면 벡터 색인도 자동으로 만든다(없으면 건너뜀)
python -m scripts.load_notices                # 학교·통합·학부대학 공지(게시판 1, 2, 3) 최근 10개씩 크롤링해 notice에 적재
python -m scripts.load_notices --boards 1 25 --limit 20   # 게시판 지정 (id는 seed/prototype_reference.json)
python -m scripts.load_notices --all --limit 5            # 활성 게시판 전부
```

- 규정: 학교 규정집 사이트의 현행 본문을 `seed/regulations_sample.json`에 받아 두었다(학칙 조문 105·부칙 149, 시행세칙 조문 92·부칙 32, 2026-08-31 시행). 기본은 이 JSON을 읽으므로 네트워크가 필요 없다. 사이트를 다시 받으려면 `--fetch`. **별표는 PDF 첨부라 아직 없다.** 같은 규정·같은 시행일이 이미 있으면 건너뛴다.
- 공지: 임시 크롤러다(크롤링 파트가 생기면 대체). 학교 공용 CMS 형식 두 가지(목록 링크가 `articleNo`인 형식, `viewBoardId·itemId`인 형식)를 읽는다. 활성 게시판 88개 중 77개가 되고, 나머지 11개(그누보드 등 다른 형식, 404·403)는 실패로 기록하고 넘어간다. 실행 기록은 `crawl_run`, 커서는 `board.last_article_no`.
  - 같은 게시판·같은 글 번호는 내용이 같으면 건너뛰고 바뀌었으면 갱신(청크도 다시). 다른 게시판에 같은 공지(말머리+제목, 14일 안, 같은 본문)가 있으면 한 공지에 게시 위치와 노출 태그만 더한다.
  - 캘린더 쪽: `notices.list_visible_notices(dept_id)`·`get_notice(id)`로 공지를 읽고, 처리 결과는 `schedules.record_processing_result(board_id, str(article_no), ...)`. 공지가 실린 게시판·글 번호는 `get_notice(id)["postings"]`(`board_id`, `article_no`, `url`)에 있다.
  - 이미지로만 된 공지는 본문이 비어 제목이 본문으로 들어간다(약 1할).

- 로그인 파트 코드(`backend/api`)는 `backend/`를 기준으로 `db.user`처럼 import한다. DB 모듈도 같은 기준이다: 서버·batch는 `backend/`에서 실행하고, test는 `tests/conftest.py`가 `backend/`를 경로에 넣는다(12-01, 빈 `backend/__init__.py` 삭제 — 있으면 `flask --app app`이 `backend.app`으로 읽어 `from api import`가 깨짐).

- 테이블 정의의 기준은 `schema.sql`이다. 열을 바꾸면 `schema.sql`과 `models.py`를 같이 고치고 `pytest backend/tests`로 둘이 맞는지 확인한다.
- 시각은 모두 UTC 문자열 `YYYY-MM-DDTHH:MM:SSZ`.
- 사용자 식별자는 서버 세션에서 꺼내 넘긴다. 요청 본문이나 LLM tool 인자로 받지 않는다.
- 사용자를 지우면 키워드·좋아요·알림·대화가 DB에서 함께 지워진다(CASCADE).

## 함수

| 모듈 | 함수 | 쓰는 파트 |
|---|---|---|
| `email_verification` | `get_code`, `upsert_code`, `increment_attempts`, `mark_code_used` | 로그인 (`api/auth`) |
| `user` | `get_user_by_id`, `get_user_by_email`, `create_user`, `update_last_login` | 로그인 |
| `profile` | `list_departments`, `list_interests`, `department_exists`, `interests_exist`, `get_department_name`, `list_user_interest_ids`, `save_profile` | 로그인 (온보딩, `/api/departments`, `/api/interests`), 채팅 |
| `errors` | `DbError` (잠금 시간 초과 등 일시 오류, API가 503으로 바꿈) | 공통 |
| `schedules` (초안) | `get_all_faculties_with_departments`, `get_department_events(id, month)`, `get_department_calendar(id, month)`, `get_events_by_ids` | 캘린더 조회 (`/api/departments`, `/api/departments/{id}/events`) |
| `schedules` (초안) | `find_events_by_notice`, `save_event_changes(events, department_id)`, `deactivate_event`, `record_processing_result`, `get_processing_result` | 일정 추출 파이프라인 |
| `schedules` (초안) | `save_google_tokens`, `get_google_tokens`, `delete_google_connection`, `get_exported_events`, `record_export` | Google 캘린더 등록 |
| `users` | `get_user_scope`, `list_departments` | 공통 (캘린더 `/api/users/me`, `/api/departments`) |
| `users` | `list_keywords`, `add_keyword`, `update_keyword`, `delete_keyword`, `set_keywords` | 키워드 (채팅 tool, 가입 직후 등록) |
| `users` | `list_user_boards`, `set_user_boards`, `list_keyword_subscribers(board_id)` | 알림 배치 |
| `notices` | `list_active_boards`, `start_crawl_run`, `finish_crawl_run(..., last_article_no)`, `set_board_active`, `last_successful_sync_at` | 크롤러 |
| `notices` | `find_posting`, `find_duplicate_candidates`, `create_notice(post, board_id, tags)`, `add_notice_posting`, `update_notice_content`, `touch_posting`, `update_notice_summary` | 크롤러 |
| `notices` | `get_notice`, `get_notice_tags`, `list_visible_notices`, `list_notices_changed_since(since, field)` | Agent, 알림, 캘린더 |
| `notifications` | `create_pending_notification`, `mark_notification_sent`, `mark_notification_failed`, `list_retryable_notifications`, `list_user_notifications` | 알림 |
| `likes` | `insert_like`, `delete_like`, `like_stats`, `count_likes_by_place_ids`, `get_liked_place_ids`, `count_user_likes`, `list_likes_by_user` | 지도 |

공유 Docs 요청과 다른 점:
- `create_notice`는 첫 게시 위치와 노출 태그까지 한 트랜잭션으로 만든다. 검색용 문서도 공지 저장·수정 때 자동으로 맞추므로 `upsert_notice_document`를 따로 부르지 않는다.
- `finish_crawl_run`은 성공했을 때만 게시판의 `last_article_no`를 올린다.
- `list_visible_notices(None)`은 학교 전체 공지만 준다 (학과를 모르는 익명 사용자).
- `list_notices_changed_since(field="content")`는 내용이 바뀐 공지 (캘린더 일정 추출용).
- `like_stats`가 좋아요 수와 내가 눌렀는지를 한 번에 준다. `delete_likes_of_user`는 CASCADE로 대신한다.

로그인 파트 코드에 맞춘 것 (11-22):
- 인증 코드는 `email_code`에 발송마다 새 행을 추가하고, 조회는 그 이메일의 최신 행만 본다. 이름은 `upsert_code`지만 덮어쓰지 않는다. 만료는 10분(로그인 코드 `CODE_TTL_SEC`).
- 반환은 로그인 코드 형식 `{id, email, department_id}`, 인증 코드 시각은 UTC datetime. DB 열 이름(`user_id`, `dept_id`, 암호화 이메일)은 그대로다.
- 관심사: `interest`(선택지) + `user_interest`(고른 것). 고른 관심사의 이름은 알림 키워드로도 쓴다 (`list_keyword_subscribers`의 `keywords`에 `source: "INTEREST"`로 들어감).

캘린더 조회·저장 계약:
- 함수 이름은 명세서 이름을 따랐고, 반환은 명세 6.1 응답 필드를 snake_case로 (`event_id`, `image_urls`, `title`, `start_at`, `end_at`, `is_all_day`, `location`, `organization`, `summary`, `source_url` …). camelCase 변환은 API 쪽.
- `title`은 `event_title`(agent 생성)이 있으면 그것, 없으면 `notice_title`. `summary`는 `description` 열.
- 일정은 UTC ISO 8601 문자열로 저장한다. 이전 날짜·시간대 없는 KST 입력도 UTC로 변환한다. 기존 KST 행은 읽을 때 UTC로 해석한다.
- `month_window(month)`는 한국 기준 앞뒤 2개월 범위의 UTC 시작·배타적 종료를 반환한다. 조회는 종료가 시작 경계와 같은 일정을 제외한다.
- 단일 Worker가 agent 호출 전에 `has_saved_notice(board_id, notice_id)`로 공지 단위 중복을 확인한다. `save_event_changes(events, department_ids)`는 검증된 일정과 모든 소속 연결을 한 트랜잭션으로 저장하고 생성 ID 목록을 반환한다. 후보별 중복 비교는 수행하지 않는다.
- `board_id`는 `board.board_id`를 가리키는 정수다. 존재하지 않는 게시판으로 저장하면 외래 키 오류로 공지 단위 저장 전체가 롤백된다. 게시판 삭제 시 일정은 유지하고 `board_id`를 NULL로 바꾸는 DB 정책도 유지한다.
- `event_title`과 유효한 `kind`가 필요하다. 후보 검증과 종료값 보정은 호출하는 Service의 책임이다.
- 캘린더는 처리 결과를 로그에 남기며 `schedule_processing` 함수는 사용하지 않는다. 기존 테이블·함수와 Google 연결 함수는 다른 호출에 대한 호환성을 위해 유지한다.
- `_event`의 기존 별칭은 ID별 조회 호출의 호환성을 위해 유지한다. 새 API는 `event_title`, `notice_title`, `organizer`, `image_path`를 명시적으로 변환한다. 수집 완료 시각은 캘린더 응답에 포함하지 않는다.

나머지 초안 (11-22, 파트 담당이 돌려볼 수 있게 임의로 구현. 쓰면서 피드백 주시면 고침):

| 모듈 | 함수 | 쓰는 파트 |
|---|---|---|
| `conversations` | `create_conversation`, `get_conversation`, `list_conversations`(사이드바), `rename_conversation`, `delete_conversation`, `claim_conversation`(익명 대화 승계) | 채팅 API |
| `conversations` | `add_message`, `list_messages`, `recall_conversation`(agent tool), `save_summary` | 채팅 API, agent |
| `conversations` | `log_tool_call`, `log_retrieval`, `list_memories`, `add_memory`, `update_memory`, `delete_memory` | agent |
| `vector_index` | `build_index()`, `search_documents(query, filters, k)` | 색인 구축(batch), agent 문서 검색 — 아래 "벡터 색인과 문서 검색" |
| `search` | `search(query, filters, k, vector_search=None)`, `get_chunks`, `chroma_where` | agent (학교정보·규정) |
| `search` | `rebuild_pending`, `rebuild_chunks`, `chunks_for_indexing`, `pending_tombstones`, `clear_tombstones`, `create_index_config`, `activate_index`, `get_active_index` | 색인(Chroma) 담당 |
| `regulations` | `upsert_regulation`, `add_regulation_version`, `list_regulations`, `get_article`, `get_annex`, `get_addenda` | 규정 수집, 규정 agent |
| `retention` | `run_all`, `purge_conversations`, `purge_email_codes`, `users_to_warn`, `mark_warned`, `delete_warned_users` | batch (`backend/`에서 `python -m db.retention`) |
| `evaluation` | `create_eval_set`, `list_eval_questions`, `hit_at_k`, `mrr`, `record_eval_run`, `list_eval_runs` | 규정 agent 평가 |

- 대화: 테이블 `session`이 대화 하나다 (로그인 세션 쿠키와 별개). 익명 대화는 `user_id` 없이 만들고 로그인하면 `claim_conversation`. 첫 user 메시지 앞 30자가 제목. `session`에 `summary`, `summary_upto_seq` 열 추가.
- 검색: agent는 보통 `vector_index.search_documents`를 부른다(아래 절). `search.search`만 직접 부르면 Chroma 없이도 돌도록 기본은 SQLite 키워드 검색(검색어 단어가 제목·본문에 들어간 비율). `vector_search(query, where, k) -> [(chunk_id, score)]`를 넘기면 벡터 검색 결과에 본문·출처를 채워 준다. 청킹은 임시 규칙 `para-v1`(문단 묶음 800자). 공지가 수정되면 청크를 지우고 tombstone을 남긴다 -> `rebuild_pending`이 다시 만든다.
- 규정: 새 버전을 넣으면 이전 버전을 닫고 검색 문서를 새 조문으로 바꾼다. `on_date`로 그날 시행 중이던 조문 조회.
- 보존: 대화 30일, 익명 대화 1일(SRS '세션 종료 시'의 근사), 인증 코드 1일, 12개월 미접속 예고 -> 30일 뒤 삭제. 예고 메일 발송은 알림 파트.

정리할 것: `users.list_departments`와 `profile.list_departments`는 반환 형식이 달라 둘 다 두었다.

## 벡터 색인과 문서 검색 (`vector_index`, 12-04)

함수 두 개만 부르면 된다.

```python
from db import vector_index

info = vector_index.build_index()        # {index_id, name, chunk_count, dimension}
hits = vector_index.search_documents("휴학 신청 기간", filters={"doc_type": "조문"}, k=5)
```

환경변수:

| 이름 | 기본값 | 뜻 |
|---|---|---|
| `OPENAI_API_KEY` | (필수) | 임베딩 호출 (`langchain-openai`의 `OpenAIEmbeddings`) |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | 임베딩 모델. 색인에 기록되고, 검색 때는 활성 색인의 모델을 쓴다 |
| `CHROMA_HOST`, `CHROMA_PORT` | 없음, `8000` | 있으면 Chroma 서버(`HttpClient`) |
| `CHROMA_PATH` | `data/chroma` | `CHROMA_HOST`가 없을 때 파일 저장 위치 (`PersistentClient`) |

`build_index()` 순서:
1. `search.rebuild_pending()` — `document` 행 중 청크가 없는 것을 청킹 (`para-v1`, 문단 묶음 800자).
2. 새 Chroma 컬렉션 `chunks-<시각>` 생성 (cosine 거리).
3. `search.chunks_for_indexing()`으로 100개씩 가져와 "문서 제목 + 청크"를 임베딩, `id = chunk_id`와 메타데이터(`doc_id`, `doc_type`, `trust_level`, `dept_id`, `campus`, `published_year`)만 넣는다. 청크 텍스트는 Chroma에 넣지 않는다.
4. `index_config`에 기록하고 활성화, tombstone 대기열 비움, 이전 컬렉션 삭제.
- 매번 전체를 새로 만든다(문서 수가 적어 증분 동기화 대신 단순하게). 공지·규정이 바뀐 뒤 다시 부르면 된다. 색인 중 오류가 나면 만들던 컬렉션을 지우고 이전 색인을 그대로 쓴다.
- 청크가 하나도 없으면 `ValueError("색인할 청크가 없음")`.

`search_documents(query, filters=None, k=5)` 순서:
1. 활성 색인이 없으면 `search.search()` 키워드 검색으로 대신한다 (Chroma·API 키 없이도 동작).
2. 검색어를 임베딩해 Chroma에서 `k×2`개를 찾는다. `filters`는 `chroma_where()`가 Chroma 조건으로 바꾼다.
3. SQLite에서 청크 텍스트·문서 정보를 붙이고 날짜 조건을 한 번 더 거른 뒤 상위 `k`개.
- 반환: `[{chunk_id, score, text, doc_id, doc_type, title, source_url, trust_level, published_at, dept_id}]`. `score`는 cosine 유사도(클수록 가까움).
- `filters` 키: `doc_type`(`조문`·`별표`·`공지사항`, 문자열 또는 목록), `trust_level`, `dept_id`(그 학과 + 학과 무관 문서), `campus`, `published_from`, `published_to`(`YYYY-MM-DD`). 사용자 학과 같은 값은 LLM 인자가 아니라 서버가 context로 넣는다.
- 검색 기록은 호출하는 쪽이 `conversations.log_retrieval`로 남긴다.

주의:
- 색인 대상은 `document` 테이블이다. 공지는 `notices.create_notice`·`update_notice_content`, 규정은 `regulations.add_regulation_version`이 `document` 행을 함께 만든다. 수작업 SQL로 `notice`·`article`만 넣으면 `document` 행이 없어 검색에 안 잡힌다.
- 다른 임베딩 모델(예: BGE-M3)을 쓰려면 `embed_documents(list[str])`, `embed_query(str)`가 있는 객체를 `embeddings=`로 넘기고 `model=`에 이름을 준다. 검색 때도 같은 객체를 넘긴다.
- LangChain의 `langchain-chroma` 래퍼는 텍스트까지 Chroma에 저장해서 쓰지 않았다(원본은 SQLite 한 곳).
- 테스트 `tests/test_vector_index.py`는 가짜 임베딩 + 메모리 Chroma라 API 키가 필요 없다.

## 설계 판단과 알려진 한계

- **SQLite + WAL**: 별도 서버 없이 파일 하나로 동작하고 등록 사용자 500명 규모(NFR-CAP-01)에 충분하다. WAL이라 읽기는 쓰기를 기다리지 않고, 쓰기는 한 번에 하나(크롤러·웹 서버가 겹치면 `busy_timeout` 5초까지 대기). `synchronous=NORMAL`은 WAL과 쓰는 표준 조합으로, commit마다 fsync하지 않아 빠르고 DB가 깨지지는 않는다(전원 차단 시 마지막 commit만 잃을 수 있음).
- **schema.sql이 기준, ORM은 매핑만**: trigger(규정 버전 기간 겹침 거부, 원본 삭제 시 문서 삭제)와 식 index를 ORM `create_all`로는 표현하기 어려워서. `test_models_match_schema`가 둘이 어긋나지 않는지 확인한다.
- **FK index**: SQLite는 FK 열에 index를 자동으로 만들지 않는다. 행이 많거나 부모가 자주 지워지는 자식 열에만 index를 두었다(schema.sql 끝). 게시판·학과 같은 기준 테이블 쪽은 행이 적어 두지 않았다.
- **LIKE 검색**: `contains(..., autoescape=True)`로 검색어의 `%`, `_`를 글자 그대로 찾는다. 값은 parameter binding이라 SQL injection은 아니다.
- **알려진 한계 1 — migration 없음**: `init_db()`는 빈 DB에만 schema.sql을 실행한다. 이미 있는 DB 파일에는 열·테이블 변경이 반영되지 않으므로 개발 중에는 DB를 다시 만든다. 운영 전에는 `PRAGMA user_version`으로 버전을 매기고 단계별 변경 스크립트(또는 Alembic)를 둔다.
- **알려진 한계 2 — 읽고 쓰는 transaction**: 기본 DEFERRED transaction에서 읽은 뒤 쓰기로 올리다 다른 쓰기와 겹치면 `busy_timeout`과 상관없이 바로 SQLITE_BUSY가 난다(예: 인증 코드 확인 후 시도 횟수 기록). 지금은 동시 쓰기가 드물어 두었고, 문제가 되면 해당 함수만 `BEGIN IMMEDIATE`로 바꾼다. `session_scope`는 잠금 오류를 `DbError`로 바꿔 API가 503으로 답한다.
