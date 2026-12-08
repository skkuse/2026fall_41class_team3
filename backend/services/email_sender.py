"""인증 코드 메일 발송. api를 import하지 않으므로 실패는 EmailSendError로 알리고, 상태 코드 변환은 라우트가 한다.

환경변수: SMTP_HOST, SMTP_PORT(기본 587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM(비면 SMTP_USER)
포트 465는 처음부터 TLS(SMTP_SSL), 그 외는 STARTTLS로 연결한다.
"""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from flask import current_app

logger = logging.getLogger(__name__)

TIMEOUT_SEC = 10


class EmailSendError(Exception):
    pass


SUBJECT = "[학교 커뮤니티] 이메일 인증 코드"
# 메일 본문 문구는 팀 확정 전 임시. 코드 유효 시간은 분 단위로 표시한다.
BODY = "인증 코드: {code}\n이 코드는 {minutes}분 동안 유효합니다.\n본인이 요청하지 않았다면 이 메일을 무시하세요."


def _settings() -> dict:
    """SMTP 설정을 읽는다. 빠진 값이 있으면 이름만(값은 제외) 담아 EmailSendError."""
    host = os.environ.get("SMTP_HOST", "").strip()
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    sender = os.environ.get("SMTP_FROM", "").strip() or user
    missing = [name for name, value in (("SMTP_HOST", host), ("SMTP_USER", user),
                                        ("SMTP_PASSWORD", password), ("SMTP_FROM", sender)) if not value]
    if missing:
        raise EmailSendError("SMTP 설정 없음: " + ", ".join(missing))
    try:
        port = int(os.environ.get("SMTP_PORT") or "587")
    except ValueError as e:
        raise EmailSendError("SMTP_PORT가 숫자가 아님") from e
    return {"host": host, "port": port, "user": user, "password": password, "sender": sender}


def _connect(host: str, port: int):
    context = ssl.create_default_context()          # 서버 인증서를 검증한다
    if port == 465:
        return smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_SEC, context=context)
    smtp = smtplib.SMTP(host, port, timeout=TIMEOUT_SEC)
    try:
        smtp.starttls(context=context)
    except Exception:
        smtp.close()
        raise
    return smtp


def send_verification_email(email: str, code: str, ttl_sec: int) -> None:
    if current_app.debug and not os.environ.get("SMTP_HOST"):
        logger.warning("[DEV 메일 우회] to=%s code=%s (유효 %d초)", email, code, ttl_sec)
        return

    try:
        cfg = _settings()
        msg = EmailMessage()
        msg["Subject"] = SUBJECT
        msg["From"] = cfg["sender"]
        msg["To"] = email
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=cfg["sender"].rpartition("@")[2] or None)
        msg.set_content(BODY.format(code=code, minutes=max(1, ttl_sec // 60)))
        with _connect(cfg["host"], cfg["port"]) as s:
            s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
    except EmailSendError:
        logger.error("인증 메일 발송 실패: SMTP 설정을 확인해 주세요", exc_info=True)
        raise
    except (smtplib.SMTPException, OSError) as e:
        # 원인(인증 실패, 연결 불가 등)을 서버 로그에만 남긴다. 코드와 수신 주소는 남기지 않는다.
        logger.error("인증 메일 발송 실패: %s: %s", type(e).__name__, e)
        raise EmailSendError(str(e)) from e
