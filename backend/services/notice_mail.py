"""알림 메일 발송 (외부 요소: SMTP). 배치 프로세스에서 쓰므로 Flask(current_app)에 의존하지 않는다.

SMTP 설정과 연결은 인증 메일(services/email_sender.py)의 것을 그대로 쓴다
(SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM / 465 는 SSL, 그 외 STARTTLS).
"""
from __future__ import annotations

import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from services.email_sender import EmailSendError, _connect, _settings


@dataclass
class SendResult:
    ok: bool
    permanent: bool = False      # True 면 다시 보내도 안 된다 (없는 수신자, 설정 없음 등)
    error: str | None = None


def send_mail(to: str, subject: str, text: str) -> SendResult:
    try:
        cfg = _settings()
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = cfg["sender"]
        msg["To"] = to
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=cfg["sender"].rpartition("@")[2] or None)
        msg.set_content(text)
        with _connect(cfg["host"], cfg["port"]) as s:
            s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
        return SendResult(ok=True)
    except EmailSendError as e:                      # SMTP 설정 없음: 다시 보내도 안 된다
        return SendResult(ok=False, permanent=True, error=str(e))
    except smtplib.SMTPRecipientsRefused as e:
        return SendResult(ok=False, permanent=True, error=str(e))
    except smtplib.SMTPResponseException as e:
        return SendResult(ok=False, permanent=500 <= e.smtp_code < 600, error=str(e))   # 5xx 영구, 4xx 일시
    except (smtplib.SMTPException, OSError) as e:
        return SendResult(ok=False, permanent=False, error=str(e))
