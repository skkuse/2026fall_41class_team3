"""Google HTTP 어댑터. 외부 응답·비밀 토큰은 오류 메시지나 로그로 전달하지 않는다."""
import base64
import hashlib
import os
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"
UNCERTAIN = "등록 결과를 확인하지 못했습니다. Google Calendar에서 일정이 추가됐는지 확인한 후, 없다면 다시 시도해 주세요."
MESSAGES = {
    "GOOGLE_AUTH_REQUIRED": "Google Calendar를 다시 연결해 주세요.",
    "GOOGLE_RATE_LIMITED": "Google Calendar 요청 한도를 초과했습니다. 잠시 후 다시 시도해 주세요.",
    "GOOGLE_API_ERROR": "Google Calendar에 일정을 추가하지 못했습니다.",
    "GOOGLE_RESULT_UNKNOWN": UNCERTAIN,
}


class GoogleError(Exception):
    def __init__(self, code="GOOGLE_API_ERROR"):
        self.code = code
        super().__init__(MESSAGES.get(code, "Google Calendar를 연결하지 못했습니다."))


class ConfigurationError(Exception):
    pass


class CertificateRequest(GoogleRequest):
    def __call__(self, *args, **kwargs):
        kwargs["timeout"] = 15
        return super().__call__(*args, **kwargs)


@dataclass(frozen=True)
class Settings:
    client_id: str
    client_secret: str
    redirect_uri: str
    frontend_url: str

    @classmethod
    def load(cls):
        return cls(os.environ.get("GOOGLE_CALENDAR_CLIENT_ID", ""),
                   os.environ.get("GOOGLE_CALENDAR_CLIENT_SECRET", ""),
                   os.environ.get("GOOGLE_CALENDAR_REDIRECT_URI", "http://127.0.0.1:5000/api/auth/google-calendar/callback"),
                   os.environ.get("GOOGLE_CALENDAR_FRONTEND_URL", "http://127.0.0.1:5173/"))

    def validate(self):
        if not self.client_id or not self.client_secret:
            raise ConfigurationError()
        for value in (self.redirect_uri, self.frontend_url):
            url = urlsplit(value)
            local = url.hostname in {"localhost", "127.0.0.1", "::1"}
            if not url.netloc or url.username or url.password or url.query or url.fragment or not (
                url.scheme == "https" or (url.scheme == "http" and local)
            ):
                raise ConfigurationError()


class GoogleClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    def authorization_url(self, pending):
        self.settings.validate()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(pending.verifier.encode()).digest()).rstrip(b"=").decode()
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": self.settings.client_id, "redirect_uri": self.settings.redirect_uri,
            "response_type": "code", "scope": "openid " + CALENDAR_SCOPE,
            "state": pending.value, "nonce": pending.nonce, "access_type": "offline",
            "prompt": "consent", "code_challenge": challenge, "code_challenge_method": "S256",
        })

    def _token(self, data):
        self.settings.validate()
        try:
            response = requests.post("https://oauth2.googleapis.com/token", data={
                **data, "client_id": self.settings.client_id, "client_secret": self.settings.client_secret,
            }, timeout=15, allow_redirects=False)
            body = response.json()
        except (requests.RequestException, ValueError):
            raise GoogleError() from None
        if response.status_code != 200 or not isinstance(body, dict):
            code = body.get("error") if isinstance(body, dict) else None
            raise GoogleError("GOOGLE_AUTH_REQUIRED" if code in {"invalid_grant", "access_denied"} else "GOOGLE_API_ERROR")
        if not isinstance(body.get("access_token"), str) or not body["access_token"] or (
            isinstance(body.get("expires_in"), bool) or not isinstance(body.get("expires_in"), (int, float))
            or not 0 < body["expires_in"] < 31536000
        ):
            raise GoogleError()
        token_type = body.get("token_type", "Bearer")
        if not isinstance(token_type, str) or token_type.lower() != "bearer":
            raise GoogleError()
        if "scope" in body and (not isinstance(body["scope"], str) or CALENDAR_SCOPE not in body["scope"].split()):
            raise GoogleError("GOOGLE_AUTH_REQUIRED")
        refresh = body.get("refresh_token")
        if refresh is not None and (not isinstance(refresh, str) or not refresh):
            raise GoogleError()
        return body

    def exchange(self, code, pending):
        token = self._token({"grant_type": "authorization_code", "code": code,
                             "redirect_uri": self.settings.redirect_uri, "code_verifier": pending.verifier})
        if CALENDAR_SCOPE not in str(token.get("scope", "")).split():
            raise GoogleError("GOOGLE_AUTH_REQUIRED")
        try:
            claims = id_token.verify_oauth2_token(token.get("id_token", ""), CertificateRequest(),
                                                self.settings.client_id)
        except (ValueError, GoogleAuthError, requests.RequestException):
            raise GoogleError() from None
        if (not isinstance(claims.get("sub"), str) or not claims["sub"] or
                claims.get("nonce") != pending.nonce or
                claims.get("azp", self.settings.client_id) != self.settings.client_id):
            raise GoogleError()
        return {**token, "sub": claims["sub"]}

    def refresh(self, refresh_token):
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def insert(self, access_token, event):
        try:
            response = requests.post(
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                headers={"Authorization": "Bearer " + access_token}, json=event,
                timeout=15, allow_redirects=False,
            )
        except requests.RequestException:
            raise GoogleError("GOOGLE_RESULT_UNKNOWN") from None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.status_code in {200, 201}:
            link = body.get("htmlLink")
            if (not isinstance(body.get("id"), str) or not body["id"] or
                    not isinstance(link, str) or urlsplit(link).scheme != "https" or
                    not urlsplit(link).netloc):
                raise GoogleError("GOOGLE_RESULT_UNKNOWN")
            return {"id": body["id"], "htmlLink": link}
        error = body.get("error", {})
        errors = error.get("errors", []) if isinstance(error, dict) else []
        reasons = {r.get("reason") for r in errors if isinstance(r, dict) and isinstance(r.get("reason"), str)} if isinstance(errors, list) else set()
        if response.status_code == 401 or (response.status_code == 403 and reasons & {"insufficientPermissions", "authError"}):
            raise GoogleError("GOOGLE_AUTH_REQUIRED")
        if response.status_code == 429 or reasons & {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}:
            raise GoogleError("GOOGLE_RATE_LIMITED")
        if response.status_code >= 500:
            raise GoogleError("GOOGLE_RESULT_UNKNOWN")
        raise GoogleError()
