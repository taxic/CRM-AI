"""Google sign-in (OAuth 2.0 with PKCE) and the small part of the Google APIs
this app uses: the calendar list, calendar events and Gmail, all read-only.

Plain HTTPS calls with httpx; no Google client library. Tokens are kept in the
integration's encrypted secret:

    {"refresh_token": "...", "access_token": "...", "expires_at": "<ISO time>"}

An access token lasts about an hour and is refreshed with the refresh token
when needed. If Google refuses the refresh token (revoked, or the app is in
"Testing" mode and seven days passed), the integration needs a new sign-in.
"""

import base64
import hashlib
import secrets as pysecrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlparse

import httpx

from app.core.config import Settings
from app.core.errors import AppError, InvalidDataError, ServiceUnavailableError
from app.integrations import secrets
from app.models import Integration
from app.models.enums import IntegrationStatus

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"

SCOPE_CALENDAR = "https://www.googleapis.com/auth/calendar.readonly"
SCOPE_GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
BASE_SCOPES = ["openid", "email"]

# Tests replace this with an httpx.MockTransport.
transport: httpx.AsyncBaseTransport | None = None


class GoogleNotConfiguredError(AppError):
    status_code = 503
    code = "google_not_configured"


class GoogleAuthError(AppError):
    """Google refused our credentials: the user must sign in again."""

    status_code = 409
    code = "google_auth_required"


class GoogleApiError(AppError):
    status_code = 502
    code = "google_error"

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.http_status = status


class SyncTokenExpiredError(GoogleApiError):
    """Calendar answered 410 Gone: start a full sync again."""


def utcnow() -> datetime:
    return datetime.now(UTC)


def require_configured(settings: Settings) -> None:
    if not settings.google_client_id or not settings.google_client_secret:
        raise GoogleNotConfiguredError(
            "Google is not set up: add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to .env "
            "(see the README, 'Connecting Google') and restart the backend and worker."
        )


def scopes_for(calendar: bool, gmail: bool) -> list[str]:
    out = list(BASE_SCOPES)
    if calendar:
        out.append(SCOPE_CALENDAR)
    if gmail:
        out.append(SCOPE_GMAIL)
    return out


# --- sign-in --------------------------------------------------------------------


@dataclass
class PendingSignIn:
    state: str
    verifier: str
    url: str


def start_sign_in(settings: Settings, scopes: list[str], *, login_hint: str | None = None):
    """The URL to send the browser to, and the state/verifier to keep (secret)."""
    require_configured(settings)
    state = pysecrets.token_urlsafe(24)
    verifier = pysecrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        # Always show the consent screen, so Google always returns a refresh token.
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if login_hint:
        params["login_hint"] = login_hint
    return PendingSignIn(state=state, verifier=verifier, url=f"{AUTH_URL}?{urlencode(params)}")


def parse_callback(*, code: str | None, state: str | None, url: str | None) -> tuple[str, str]:
    """(code, state) from the callback's parameters, or from the URL the user pasted."""
    if url and not code:
        text = url.strip()
        query = urlparse(text).query if "?" in text else text.lstrip("?")
        params = parse_qs(query)
        if "error" in params:
            raise InvalidDataError(f"Google sign-in was not completed: {params['error'][0]}")
        code = (params.get("code") or [None])[0]
        state = state or (params.get("state") or [None])[0]
    if not code or not state:
        raise InvalidDataError(
            "That does not look like the address Google sent you back to: it needs "
            "'code=' and 'state=' in it. Copy the whole address from the browser's address bar."
        )
    return code, state


# --- HTTP ------------------------------------------------------------------------


def _client(settings: Settings) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=settings.integration_timeout_seconds,
        transport=transport,
        headers={"User-Agent": "opsys-personal-operations"},
    )


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    err = body.get("error")
    if isinstance(err, dict):
        return err.get("message") or f"HTTP {response.status_code}"
    if isinstance(err, str):
        return body.get("error_description") or err
    return f"HTTP {response.status_code}"


async def _token_request(settings: Settings, data: dict[str, str]) -> dict[str, Any]:
    require_configured(settings)
    payload = {
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        **data,
    }
    try:
        async with _client(settings) as client:
            response = await client.post(TOKEN_URL, data=payload)
    except httpx.HTTPError as exc:
        raise ServiceUnavailableError(f"Cannot reach Google: {exc.__class__.__name__}") from exc
    if response.status_code >= 400:
        message = _error_message(response)
        if response.status_code in (400, 401) and (
            "invalid_grant" in response.text or "unauthorized_client" in response.text
        ):
            raise GoogleAuthError(f"Google refused the sign-in ({message}). Sign in again.")
        raise GoogleApiError(f"Google sign-in failed: {message}", status=response.status_code)
    return response.json()


def _store_tokens(tokens: dict[str, Any], body: dict[str, Any], now: datetime) -> dict[str, Any]:
    out = dict(tokens)
    out["access_token"] = body["access_token"]
    out["expires_at"] = (now + timedelta(seconds=int(body.get("expires_in", 3600)))).isoformat()
    if body.get("refresh_token"):
        out["refresh_token"] = body["refresh_token"]
    if body.get("scope"):
        out["scopes"] = body["scope"].split()
    return out


async def exchange_code(
    settings: Settings, code: str, verifier: str, now: datetime | None = None
) -> dict[str, Any]:
    body = await _token_request(
        settings,
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": settings.google_redirect_uri,
        },
    )
    tokens = _store_tokens({}, body, now or utcnow())
    if not tokens.get("refresh_token"):
        raise GoogleApiError(
            "Google did not return a refresh token. Remove this app's access at "
            "https://myaccount.google.com/permissions and connect again."
        )
    return tokens


class GoogleSession:
    """Authorised calls for one integration. Refreshed tokens are written back to
    the integration (encrypted) and saved with the caller's transaction."""

    def __init__(self, settings: Settings, integration: Integration, *, clock=utcnow):
        self.settings = settings
        self.integration = integration
        self.clock = clock
        self.tokens = secrets.decrypt(settings, integration.secret)
        if not self.tokens.get("refresh_token"):
            raise GoogleAuthError("This Google connection is not signed in yet.")

    @property
    def granted(self) -> set[str]:
        return set(self.tokens.get("scopes") or [])

    def _expired(self) -> bool:
        expires = self.tokens.get("expires_at")
        if not self.tokens.get("access_token") or not expires:
            return True
        return datetime.fromisoformat(expires) - timedelta(seconds=60) <= self.clock()

    async def refresh(self) -> None:
        try:
            body = await _token_request(
                self.settings,
                {"grant_type": "refresh_token", "refresh_token": self.tokens["refresh_token"]},
            )
        except GoogleAuthError:
            self.integration.status = IntegrationStatus.needs_auth
            raise
        self.tokens = _store_tokens(self.tokens, body, self.clock())
        self.integration.secret = secrets.encrypt(self.settings, self.tokens)

    async def get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._expired():
            await self.refresh()
        for attempt in (1, 2):
            headers = {"Authorization": f"Bearer {self.tokens['access_token']}"}
            try:
                async with _client(self.settings) as client:
                    response = await client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                raise ServiceUnavailableError(
                    f"Cannot reach Google: {exc.__class__.__name__}"
                ) from exc
            if response.status_code == 401 and attempt == 1:
                await self.refresh()
                continue
            break
        if response.status_code == 410:
            raise SyncTokenExpiredError("sync token expired", status=410)
        if response.status_code == 401:
            self.integration.status = IntegrationStatus.needs_auth
            raise GoogleAuthError("Google no longer accepts this sign-in. Sign in again.")
        if response.status_code == 403 and "insufficient" in response.text.lower():
            raise GoogleAuthError(
                "This Google connection was not given access to that. Sign in again and "
                "tick every permission on Google's consent screen."
            )
        if response.status_code >= 400:
            raise GoogleApiError(
                f"Google answered: {_error_message(response)}", status=response.status_code
            )
        return response.json()

    # --- APIs ---------------------------------------------------------------

    async def userinfo(self) -> dict[str, Any]:
        return await self.get(USERINFO_URL)

    async def calendars(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page: str | None = None
        while True:
            params: dict[str, Any] = {"maxResults": 250}
            if page:
                params["pageToken"] = page
            body = await self.get(f"{CALENDAR_API}/users/me/calendarList", params)
            items.extend(body.get("items", []))
            page = body.get("nextPageToken")
            if not page:
                return items

    async def events_page(
        self,
        calendar_id: str,
        *,
        sync_token: str | None,
        page_token: str | None,
        time_min: datetime | None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"maxResults": 2500}
        if page_token:
            params["pageToken"] = page_token
        if sync_token:
            params["syncToken"] = sync_token
        elif time_min is not None:
            params["timeMin"] = time_min.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return await self.get(f"{CALENDAR_API}/calendars/{_quote(calendar_id)}/events", params)

    async def gmail_list(self, query: str, limit: int) -> list[str]:
        ids: list[str] = []
        page: str | None = None
        while len(ids) < limit:
            params: dict[str, Any] = {"q": query, "maxResults": min(100, limit - len(ids))}
            if page:
                params["pageToken"] = page
            body = await self.get(f"{GMAIL_API}/messages", params)
            ids.extend(m["id"] for m in body.get("messages", []))
            page = body.get("nextPageToken")
            if not page:
                break
        return ids[:limit]

    async def gmail_message(self, message_id: str, *, full: bool = False) -> dict[str, Any]:
        params: dict[str, Any]
        if full:
            params = {"format": "full"}
        else:
            params = {
                "format": "metadata",
                "metadataHeaders": ["From", "To", "Cc", "Subject", "Date"],
            }
        return await self.get(f"{GMAIL_API}/messages/{_quote(message_id)}", params)


def _quote(value: str) -> str:
    return quote(value, safe="")
