"""메일 발송 (services/email_sender). 실제 SMTP 서버 없이 smtplib을 가짜로 바꿔 확인한다."""
import smtplib

import pytest
from flask import Flask

from services import email_sender

ENV = {"SMTP_HOST": "smtp.example.com", "SMTP_PORT": "587", "SMTP_USER": "bot@example.com",
       "SMTP_PASSWORD": "pw", "SMTP_FROM": "학교 커뮤니티 <bot@example.com>"}


class FakeSMTP:
    instances = []
    fail_login = False

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.timeout, self.context = host, port, timeout, context
        self.calls, self.sent = [], []
        self.closed = False
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def starttls(self, context=None):
        self.calls.append("starttls")
        self.context = context

    def login(self, user, password):
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.sent.append(msg)

    def close(self):
        self.closed = True


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.instances, FakeSMTP.fail_login = [], False
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    for k in ENV:
        monkeypatch.setenv(k, ENV[k])
    return FakeSMTP


@pytest.fixture
def app_ctx():
    app = Flask(__name__)
    with app.app_context():
        yield app


def test_sends_code_with_starttls(smtp, app_ctx):
    email_sender.send_verification_email("20240001@g.skku.edu", "123456", 180)
    s = smtp.instances[0]
    assert (s.host, s.port) == ("smtp.example.com", 587)
    assert s.calls == ["starttls", ("login", "bot@example.com", "pw")]
    assert s.context is not None                                        # 인증서 검증 context 사용
    msg = s.sent[0]
    assert msg["To"] == "20240001@g.skku.edu" and msg["Subject"] == email_sender.SUBJECT
    assert "123456" in msg.get_content() and "3분" in msg.get_content()
    assert msg["Date"] and msg["Message-ID"]


def test_port_465_uses_implicit_tls(smtp, app_ctx, monkeypatch):
    monkeypatch.setenv("SMTP_PORT", "465")
    email_sender.send_verification_email("a@skku.edu", "111111", 60)
    assert smtp.instances[0].port == 465 and "starttls" not in smtp.instances[0].calls


def test_from_falls_back_to_user(smtp, app_ctx, monkeypatch):
    monkeypatch.setenv("SMTP_FROM", "")
    email_sender.send_verification_email("a@skku.edu", "111111", 60)
    assert smtp.instances[0].sent[0]["From"] == "bot@example.com"


def test_min_one_minute(smtp, app_ctx):
    email_sender.send_verification_email("a@skku.edu", "111111", 30)
    assert "1분" in smtp.instances[0].sent[0].get_content()


def test_login_failure_raises_send_error(smtp, app_ctx):
    smtp.fail_login = True
    with pytest.raises(email_sender.EmailSendError):
        email_sender.send_verification_email("a@skku.edu", "111111", 180)


def test_connection_failure_raises_send_error(smtp, app_ctx, monkeypatch):
    def boom(*a, **k):
        raise OSError("connection refused")
    monkeypatch.setattr(smtplib, "SMTP", boom)
    with pytest.raises(email_sender.EmailSendError):
        email_sender.send_verification_email("a@skku.edu", "111111", 180)


@pytest.mark.parametrize("missing", ["SMTP_USER", "SMTP_PASSWORD"])
def test_missing_setting_raises_and_names_it(smtp, app_ctx, monkeypatch, missing):
    monkeypatch.setenv(missing, "")
    with pytest.raises(email_sender.EmailSendError, match=missing):
        email_sender.send_verification_email("a@skku.edu", "111111", 180)
    assert smtp.instances == []


def test_bad_port_raises(smtp, app_ctx, monkeypatch):
    monkeypatch.setenv("SMTP_PORT", "abc")
    with pytest.raises(email_sender.EmailSendError):
        email_sender.send_verification_email("a@skku.edu", "111111", 180)


def test_debug_without_host_skips_sending(monkeypatch, caplog):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    app = Flask(__name__)
    app.debug = True
    with app.app_context():
        email_sender.send_verification_email("a@skku.edu", "654321", 180)     # 예외 없이 로그만
    assert "654321" in caplog.text


def test_debug_with_host_really_sends(smtp, monkeypatch):
    app = Flask(__name__)
    app.debug = True
    with app.app_context():
        email_sender.send_verification_email("a@skku.edu", "111111", 180)
    assert smtp.instances and smtp.instances[0].sent
