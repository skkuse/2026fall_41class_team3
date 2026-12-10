"""크롤링·알림이 주고받는 자료형. Flask, DB, LangChain에 의존하지 않는다."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Board:
    """board 테이블 한 행 (크롤링 현황).

    last_article_no: 마지막으로 읽은 글 번호. 이보다 큰 번호가 새 글이다. 0이면 아직 수집한 적 없음 (DB 기본값).
    범위는 열로 판단한다: dept_id가 있으면 학과, faculty_id만 있으면 단과대학, 둘 다 없으면 학교 게시판.
    """
    board_id: int
    name: str
    list_url: str
    allowed_host: str
    parser_type: str
    faculty_id: int | None = None
    dept_id: int | None = None
    last_article_no: int = 0
    consecutive_failures: int = 0

    @property
    def scope(self) -> str:
        if self.dept_id is not None:
            return "dept"
        if self.faculty_id is not None:
            return "faculty"
        return "school"

    @property
    def tag(self) -> dict:
        """DB notice_tag 한 줄: 이 게시판에 실린 공지가 누구에게 보이는지."""
        scope = {"school": "SCHOOL", "faculty": "COLLEGE", "dept": "DEPT"}[self.scope]
        return {"scope": scope, "faculty_id": self.faculty_id if scope == "COLLEGE" else None,
                "dept_id": self.dept_id if scope == "DEPT" else None}

    @classmethod
    def from_row(cls, row: dict) -> "Board":
        return cls(
            board_id=row["board_id"], name=row["name"], list_url=row["list_url"],
            allowed_host=row["allowed_host"], parser_type=row["parser_type"],
            faculty_id=row.get("faculty_id"), dept_id=row.get("dept_id"),
            last_article_no=row.get("last_article_no") or 0,
            consecutive_failures=row.get("consecutive_failures") or 0,
        )


@dataclass
class PostRef:
    """목록 페이지에서 얻은 글 하나."""
    article_no: int | None       # 링크 주소의 글 ID
    url: str
    title: str                   # 말머리를 뗀 제목
    category: str = ""           # 말머리. 없으면 ""
    posted_at: date | None = None
    is_pinned: bool = False      # 번호 대신 "공지"가 붙은 상단 고정 글


@dataclass
class CrawledPost:
    """상세 페이지까지 수집한 글. services/notice_store.py 가 DB notice 로 저장한다."""
    board_id: int
    article_no: int | None
    is_pinned: bool
    post_key: str                # "n:<DB article_no>" (번호 없는 글은 제목 해시로 만든 음수)
    category: str
    title: str
    body_text: str               # 본문 영역을 찾지 못하면 "" (제목·말머리로만 매칭)
    posted_at: date | None
    url: str
    attachments: list[dict] = field(default_factory=list)   # [{name, url}]
    images: list[str] = field(default_factory=list)         # 본문 안 그림 주소 (절대 주소)

    def to_dict(self) -> dict:
        """로그·디버깅용 dict. 날짜는 YYYY-MM-DD 문자열."""
        return {
            "board_id": self.board_id, "article_no": self.article_no, "is_pinned": self.is_pinned,
            "post_key": self.post_key, "category": self.category, "title": self.title,
            "body_text": self.body_text,
            "posted_at": self.posted_at.isoformat() if self.posted_at else None,
            "url": self.url, "attachments": [dict(a) for a in self.attachments],
            "images": list(self.images),
        }
