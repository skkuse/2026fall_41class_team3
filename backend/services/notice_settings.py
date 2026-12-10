"""공지 크롤링·키워드 알림 기능의 상수. 값을 바꿀 때는 이 파일만 수정.

값은 팀이 확정하기 전의 제안값이다.
"""
import os
from pathlib import Path

# 저장소 루트의 data/ (.gitignore 에 들어 있다). 서버 DB(data/app.db)와 같은 폴더.
DATA_DIR = Path(__file__).resolve().parents[2] / "data"

# --- 크롤링 ---------------------------------------------------------------
CRAWL_INTERVAL_SEC = 3600       # 수집 주기 (1시간 이상, NFR-PRF-05)
REQUEST_INTERVAL_SEC = 1.0      # 같은 호스트에 보내는 요청 사이 최소 간격
REQUEST_TIMEOUT_SEC = 10        # 게시판 요청 타임아웃
USER_AGENT = "SKKU-Mate-NoticeBot/0.1 (course project)"
MAX_LIST_PAGES = 10             # 한 주기에 넘겨 보는 목록 쪽수 상한
LIST_PAGE_SIZE = 10             # 목록 한 쪽의 글 수 (skku_cms 게시판의 articleLimit)
MAX_CONSECUTIVE_FAILURES = 5    # 이 횟수만큼 연속으로 실패한 게시판은 수집을 멈춘다
DUPLICATE_WINDOW_DAYS = 14      # 같은 공지(말머리+제목+본문)를 다른 게시판에서 또 보면 이 기간 안에는 메일을 다시 보내지 않는다

# --- 공지는 DB에 저장하지 않는다 ------------------------------------------------
# 수집한 공지는 캘린더 파트에 파일로 넘기고 버린다. 남기는 것은 '이미 본 글' 표시와 '보낸 메일' 표시뿐이다.
STATE_PATH = Path(os.environ.get("NOTICE_STATE_PATH") or DATA_DIR / "notice_state.json")
SEEN_KEEP_PER_BOARD = 300       # 게시판마다 기억하는 '이미 본 글' 수 (고정 공지·번호 없는 글 판정용)

# --- 캘린더 파트로 넘기기 ----------------------------------------------------
# 게시판마다 새 글이 있으면 JSONL 파일 하나. 형식은 캘린더 파트 crawler.py 출력과 같다
# ({boardId, noticeId, title, content, sourceUrl, images: [{contentType, dataBase64}]}).
# 주기 끝에 캘린더 Worker 로 넘기고, 넘긴 파일은 지운다 (쌓아 두는 곳이 아니라 잠깐 거치는 우체통).
CALENDAR_WORKER_TIMEOUT_SEC = 1800   # Worker 한 번(파일 1개)의 최대 시간
CALENDAR_INBOX_DIR = Path(os.environ.get("CALENDAR_INBOX_DIR") or DATA_DIR / "calendar_inbox")
MAX_IMAGE_BYTES = 10 * 1024 * 1024   # 넘길 그림 1장의 최대 크기 (캘린더는 첫 그림만 쓴다)

# --- 알림 메일 ------------------------------------------------------------
MAIL_ATTEMPTS = 3               # 일시 오류일 때 그 자리에서 시도하는 횟수 (첫 시도 포함)
MAIL_SUBJECT_PREFIX = "[스꾸 메이트]"

# --- 관심 키워드 -----------------------------------------------------------
MAX_KEYWORDS = 10               # 사용자당 알림 키워드 최대 개수 (온보딩 관심사 + 직접 등록한 키워드 합계)
KEYWORD_MAX_LEN = 30            # DB interest_keyword.keyword 의 길이 제한 (schema.sql CHECK 1~30자)

# --- 기본 관심 게시판 --------------------------------------------------------
# 관심 게시판을 저장한 적 없는 사용자는 학교 + 소속 단과대학 + 소속 학과 + 상위 학부 게시판을 받는다.
# 전공 학과 id → 상위 학부 학과 id. 학과 id 는 db/seed/prototype_reference.json 이 정한다
# (db/seed/department_ids.md). 전공 학생은 학부 공지와 자기 전공 공지만 받고 다른 전공 공지는 받지 않는다.
MAJOR_PARENT_DEPT = {
    73: 51, 74: 51, 75: 51, 76: 51,   # 데이터사이언스·인공지능·컬처앤테크놀로지·자기설계 융합전공 → 글로벌융합학부
    77: 70, 78: 70,                   # AI융합운영전공·산업인공지능전공 → 응용AI융합학부
}
