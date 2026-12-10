"""HTTP 응답과 로컬 RSA 서명 토큰으로 Google 어댑터를 검증한다. 외부 호출은 없다."""
import json
import time
from types import SimpleNamespace

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import crypt, jwt

from google_calendar import client as module
from google_calendar.client import CALENDAR_SCOPE, ConfigurationError, GoogleClient, GoogleError, Settings
from google_calendar.state import StateStore


@pytest.fixture
def client():
    return GoogleClient(Settings("cid", "secret", "http://127.0.0.1:5000/api/auth/google-calendar/callback", "http://127.0.0.1:5173/"))


class Response:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


@pytest.mark.parametrize("status,reason,code", [
    (401, "authError", "GOOGLE_AUTH_REQUIRED"), (403, "insufficientPermissions", "GOOGLE_AUTH_REQUIRED"),
    (403, "forbidden", "GOOGLE_API_ERROR"), (403, "rateLimitExceeded", "GOOGLE_RATE_LIMITED"),
    (429, "", "GOOGLE_RATE_LIMITED"), (400, "invalid", "GOOGLE_API_ERROR"),
    (503, "backendError", "GOOGLE_RESULT_UNKNOWN"),
])
def test_google_error_classification(client, monkeypatch, status, reason, code):
    calls = []
    def post(url, **kwargs):
        calls.append((url, kwargs))
        return Response(status, {"error": {"errors": [{"reason": reason}], "message": "private raw response"}})
    monkeypatch.setattr(module.requests, "post", post)
    with pytest.raises(GoogleError) as error:
        client.insert("secret-token", {"summary": "행사"})
    assert error.value.code == code and "private" not in str(error.value)
    assert len(calls) == 1 and calls[0][1]["timeout"] == 15 and not calls[0][1]["allow_redirects"]


@pytest.mark.parametrize("response", [requests.Timeout(), requests.ConnectionError(), Response(200, {"id": "x"}),
                                     Response(200, ValueError()), Response(200, {"id": "x", "htmlLink": "javascript:alert(1)"})])
def test_uncertain_results_are_not_retried(client, monkeypatch, response):
    calls = []
    def post(*args, **kwargs):
        calls.append(1)
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(module.requests, "post", post)
    with pytest.raises(GoogleError) as error:
        client.insert("token", {})
    assert error.value.code == "GOOGLE_RESULT_UNKNOWN" and len(calls) == 1


@pytest.mark.parametrize("changes", [{}, {"aud": "other-client"}, {"iss": "https://evil.example"},
                                     {"exp": 1}, {"nonce": "wrong"}, {"sub": ""}, {"azp": "other-client"}])
def test_oidc_signature_audience_issuer_expiry_and_nonce(client, monkeypatch, changes):
    pending = StateStore().issue(1, "session")
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    claims = {"iss": "https://accounts.google.com", "aud": "cid", "sub": "stable-sub", "iat": int(time.time()),
              "exp": int(time.time()) + 3600, "nonce": pending.nonce, **changes}
    token = jwt.encode(crypt.RSASigner.from_string(pem, key_id="test-key"), claims).decode()
    monkeypatch.setattr(module.requests, "post", lambda *a, **k: Response(200, {
        "access_token": "token", "expires_in": 3600, "scope": "openid " + CALENDAR_SCOPE,
        "id_token": token,
    }))
    monkeypatch.setattr(module, "CertificateRequest", lambda: lambda *a, **k: SimpleNamespace(
        status=200, data=json.dumps({"test-key": public}).encode()))
    if changes:
        with pytest.raises(GoogleError):
            client.exchange("code", pending)
    else:
        assert client.exchange("code", pending)["sub"] == "stable-sub"


def test_forged_signature_is_rejected(client, monkeypatch):
    pending = StateStore().issue(1, "s")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    wrong_public = other.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    token = jwt.encode(crypt.RSASigner.from_string(pem, key_id="k"), {"iss": "accounts.google.com", "aud": "cid",
        "iat": int(time.time()), "exp": int(time.time()) + 3600, "sub": "x", "nonce": pending.nonce}).decode()
    monkeypatch.setattr(module.requests, "post", lambda *a, **k: Response(200, {
        "access_token": "t", "expires_in": 3600, "scope": CALENDAR_SCOPE, "id_token": token}))
    monkeypatch.setattr(module, "CertificateRequest", lambda: lambda *a, **k: SimpleNamespace(
        status=200, data=json.dumps({"k": wrong_public}).encode()))
    with pytest.raises(GoogleError):
        client.exchange("code", pending)


@pytest.mark.parametrize("url", ["https://evil.example/?return=x", "javascript:alert(1)", "http://public.example/", "https://u:p@example.com/", "//example.com/"])
def test_return_url_is_server_configured_and_validated(url):
    with pytest.raises(ConfigurationError):
        Settings("c", "s", "http://127.0.0.1:5000/callback", url).validate()


@pytest.mark.parametrize("body", [{"error": "invalid_grant"}, {"error": "access_denied"}])
def test_invalid_grant_requires_connection(client, monkeypatch, body):
    monkeypatch.setattr(module.requests, "post", lambda *a, **k: Response(400, body))
    with pytest.raises(GoogleError) as error:
        client.refresh("expired-refresh")
    assert error.value.code == "GOOGLE_AUTH_REQUIRED"
