"""Phase 7: integrations. Google (Calendar + Gmail) against a fake Google API,
and the MCP client against an in-process MCP server."""

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from sqlalchemy import select

from app.integrations import google as google_api
from app.integrations import mcp as mcp_client
from app.integrations import secrets
from app.integrations.google_sync import event_fields, recurrence_from
from app.integrations.tools import email_body
from app.models import Integration

from . import test_automation
from .conftest import make_settings
from .scripted_model import answer, call
from .test_automation import NOW, Env, ok

env = test_automation.env  # the Phase 6 test environment fixture

KEY = "a-long-random-test-passphrase"
GOOGLE_ENV = dict(
    integration_secret_key=KEY,
    google_client_id="client-123.apps.googleusercontent.com",
    google_client_secret="shh-client-secret",
)


# --- pure functions -------------------------------------------------------------------


def test_secrets_round_trip_and_wrong_key():
    settings = make_settings(integration_secret_key=KEY)
    token = secrets.encrypt(settings, {"refresh_token": "r-1"})
    assert "r-1" not in token
    assert secrets.decrypt(settings, token) == {"refresh_token": "r-1"}
    with pytest.raises(secrets.SecretUnreadableError):
        secrets.decrypt(make_settings(integration_secret_key="other"), token)
    with pytest.raises(secrets.SecretKeyMissingError):
        secrets.encrypt(make_settings(), {"a": 1})


def test_google_event_mapping():
    timed, note = event_fields(
        {
            "id": "e1",
            "summary": "Standup",
            "start": {"dateTime": "2030-03-04T09:00:00+01:00", "timeZone": "Europe/Madrid"},
            "end": {"dateTime": "2030-03-04T09:15:00+01:00", "timeZone": "Europe/Madrid"},
            "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=20300401T075959Z", "EXDATE:..."],
        },
        "UTC",
    )
    assert note is None
    assert timed["timezone"] == "Europe/Madrid" and not timed["all_day"]
    assert timed["starts_at"] == datetime(2030, 3, 4, 8, 0, tzinfo=UTC)
    # Google's UTC UNTIL becomes local time in the event's zone (UTC+2 in April).
    assert timed["recurrence_rule"] == "FREQ=WEEKLY;BYDAY=MO;UNTIL=20300401T095959"

    day, _ = event_fields(
        {"id": "e2", "start": {"date": "2030-03-05"}, "end": {"date": "2030-03-07"}},
        "America/New_York",
    )
    assert day["all_day"] and day["title"] == "(no title)"
    assert day["timezone"] == "America/New_York"
    assert day["ends_at"] - day["starts_at"] == timedelta(days=2)

    rule, note = recurrence_from(["RRULE:FREQ=HOURLY"], "UTC")
    assert rule is None and "single event" in note


def test_email_body_prefers_plain_text_and_strips_html():
    def enc(text):
        return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")

    plain = {
        "mimeType": "multipart/alternative",
        "parts": [
            {"mimeType": "text/plain", "body": {"data": enc("Hello Ana")}},
            {"mimeType": "text/html", "body": {"data": enc("<p>Hello <b>Ana</b></p>")}},
        ],
    }
    assert email_body(plain) == "Hello Ana"
    html_only = {
        "mimeType": "text/html",
        "body": {"data": enc("<style>x{}</style><p>Hi&amp;bye</p><p>Two</p>")},
    }
    assert email_body(html_only) == "Hi&bye\nTwo"


def test_pasted_callback_address_is_parsed():
    code, state = google_api.parse_callback(
        code=None,
        state=None,
        url="http://localhost:3000/integrations/google/callback?state=s1&code=c1&scope=x",
    )
    assert (code, state) == ("c1", "s1")
    with pytest.raises(Exception, match="access_denied"):
        google_api.parse_callback(code=None, state=None, url="http://x/cb?error=access_denied")


# --- a fake Google -------------------------------------------------------------------------


def _ms(dt: datetime) -> str:
    return str(int(dt.timestamp() * 1000))


class FakeGoogle:
    def __init__(self):
        self.events = {
            "primary": [
                {
                    "id": "ev1",
                    "status": "confirmed",
                    "summary": "Dentist",
                    "htmlLink": "https://calendar.google.com/ev1",
                    "start": {"dateTime": "2030-03-06T10:00:00Z", "timeZone": "Europe/London"},
                    "end": {"dateTime": "2030-03-06T11:00:00Z"},
                    "attendees": [
                        {"email": "ANA@example.com", "responseStatus": "accepted"},
                        {"email": "stranger@example.com"},
                    ],
                },
                {
                    "id": "ev2",
                    "status": "confirmed",
                    "summary": "Team sync",
                    "start": {"dateTime": "2030-03-04T09:00:00Z", "timeZone": "UTC"},
                    "end": {"dateTime": "2030-03-04T09:30:00Z"},
                    "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO"],
                },
                {  # a moved occurrence of a series: not importable yet
                    "id": "ev2_20300311",
                    "recurringEventId": "ev2",
                    "start": {"dateTime": "2030-03-11T10:00:00Z"},
                    "end": {"dateTime": "2030-03-11T10:30:00Z"},
                },
            ],
            "work@group.calendar.google.com": [
                {
                    "id": "w1",
                    "summary": "Offsite",
                    "start": {"date": "2030-03-10"},
                    "end": {"date": "2030-03-11"},
                }
            ],
        }
        self.changes: dict[str, list[dict]] = {}
        self.refresh_ok = True
        self.scopes = f"openid email {google_api.SCOPE_CALENDAR} {google_api.SCOPE_GMAIL}"
        self.requests: list[str] = []
        self.messages = {
            "m1": {  # from a known person
                "id": "m1",
                "internalDate": _ms(NOW - timedelta(days=1)),
                "snippet": "About the invoice",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "Ana Lopez <ana@example.com>"},
                        {"name": "To", "value": "me@example.com"},
                        {"name": "Subject", "value": "Invoice"},
                    ],
                    "mimeType": "text/plain",
                    "body": {"data": base64.urlsafe_b64encode(b"Please pay by Friday.").decode()},
                },
            },
            "m2": {  # newsletter: nobody known
                "id": "m2",
                "internalDate": _ms(NOW - timedelta(days=2)),
                "snippet": "Deals",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "news@shop.example"},
                        {"name": "To", "value": "me@example.com"},
                        {"name": "Subject", "value": "Deals"},
                    ]
                },
            },
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append(f"{request.method} {request.url.host}{path}")
        if request.url.host == "oauth2.googleapis.com":
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                assert form["code"] == ["good-code"] and form["code_verifier"][0]
                assert form["client_secret"] == ["shh-client-secret"]
                return httpx.Response(
                    200,
                    json={
                        "access_token": "at-1",
                        "expires_in": 3599,
                        "refresh_token": "rt-1",
                        "scope": self.scopes,
                    },
                )
            if not self.refresh_ok:
                return httpx.Response(
                    400, json={"error": "invalid_grant", "error_description": "Token revoked"}
                )
            return httpx.Response(200, json={"access_token": "at-2", "expires_in": 3599})
        assert request.headers["authorization"].startswith("Bearer at-")
        if path == "/v1/userinfo":
            return httpx.Response(200, json={"email": "Me@Example.com"})
        if path.endswith("/users/me/calendarList"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "primary",
                            "summary": "me@example.com",
                            "primary": True,
                            "timeZone": "Europe/London",
                        },
                        {
                            "id": "work@group.calendar.google.com",
                            "summary": "Work",
                            "timeZone": "UTC",
                        },
                    ]
                },
            )
        if "/calendars/" in path and path.endswith("/events"):
            cal = path.split("/calendars/")[1].rsplit("/events", 1)[0]
            cal = cal.replace("%40", "@")
            token = request.url.params.get("syncToken")
            if token:
                items = self.changes.pop(cal, [])
            else:
                assert request.url.params.get("timeMin")
                items = self.events[cal]
            return httpx.Response(200, json={"items": items, "nextSyncToken": f"tok-{cal}"})
        if path.endswith("/messages"):
            assert "after:" in request.url.params["q"] or request.url.params["q"] == "invoice"
            return httpx.Response(200, json={"messages": [{"id": i} for i in self.messages]})
        if "/messages/" in path:
            return httpx.Response(200, json=self.messages[path.rsplit("/", 1)[1]])
        return httpx.Response(404, json={"error": {"message": f"unexpected {path}"}})


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(google_api, "transport", httpx.MockTransport(fake.handler))
    return fake


def connect_google(e: Env, **body):
    started = e.post("/api/integrations/google/connect", {"calendar": True, "gmail": True, **body})
    query = parse_qs(urlparse(started["auth_url"]).query)
    assert query["access_type"] == ["offline"] and query["code_challenge_method"] == ["S256"]
    assert google_api.SCOPE_GMAIL in query["scope"][0]
    pasted = f"{e.settings.google_redirect_uri}?state={query['state'][0]}&code=good-code"
    return e.post("/api/integrations/google/callback", {"url": pasted})


def test_info_reports_missing_setup(env):
    e = env()
    info = e.get("/api/integrations/info")
    assert info["google_configured"] is False and info["secret_key_set"] is False
    response = e.client.post("/api/integrations/google/connect", json={})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "google_not_configured"


def test_google_sign_in_sync_and_mirror(env, google):
    e = env(**GOOGLE_ENV)
    ana = e.post("/api/people", {"name": "Ana Lopez", "email": "ana@example.com"}, 201)

    g = connect_google(e)
    assert g["status"] == "connected" and g["account"] == "me@example.com"
    assert g["name"] == "Google (me@example.com)" and g["calendar"] and g["gmail"]
    assert [(c["name"], c["selected"]) for c in g["calendars"]] == [
        ("me@example.com", True),
        ("Work", False),
    ]
    # Credentials never leave the backend, and are encrypted at rest.
    assert "rt-1" not in json.dumps(e.get(f"/api/integrations/{g['id']}"))
    [row] = e.query(select(Integration))
    assert "rt-1" not in row.secret and "at-1" not in row.secret

    # The pasted link works once only.
    again = e.client.post("/api/integrations/google/callback", json={"code": "x", "state": "y"})
    assert again.status_code == 422

    assert e.run("integrations") is None  # records each sync on its own
    [run] = e.get(f"/api/integrations/{g['id']}/runs")
    assert run["status"] == "succeeded"
    assert run["summary"] == "Google (me@example.com): 2 events created, 1 email recorded"

    events = {ev["title"]: ev for ev in e.get("/api/events")["items"]}
    assert set(events) == {"Dentist", "Team sync"}
    dentist = events["Dentist"]
    assert dentist["origin"] == "integration" and dentist["timezone"] == "Europe/London"
    assert [a["person_id"] for a in dentist["attendees"]] == [ana["id"]]
    assert dentist["attendees"][0]["response"] == "accepted"
    assert events["Team sync"]["recurrence_rule"] == "FREQ=WEEKLY;BYDAY=MO"
    source = e.get(f"/api/sources/{dentist['source_id']}")
    assert source["external_id"] == "google:primary:ev1"
    assert source["uri"] == "https://calendar.google.com/ev1"

    [mail] = e.get("/api/interactions")["items"]
    assert mail["kind"] == "email" and mail["direction"] == "inbound"
    assert mail["title"] == "Invoice" and mail["participants"][0]["role"] == "sender"
    detail = e.get(f"/api/integrations/{g['id']}")
    assert detail["imported_events"] == 2 and detail["imported_emails"] == 1
    assert detail["next_sync_at"] > detail["last_sync_at"]

    # Changes in Google: one event edited, one deleted. Re-imported mail is skipped.
    google.changes["primary"] = [
        {**google.events["primary"][0], "summary": "Dentist (moved)"},
        {"id": "ev2", "status": "cancelled"},
    ]
    e.post(f"/api/integrations/{g['id']}/sync")
    e.run("integrations", NOW + timedelta(minutes=1))
    titles = [ev["title"] for ev in e.get("/api/events")["items"]]
    assert titles == ["Dentist (moved)"]
    assert e.get("/api/interactions")["total"] == 1
    assert any("syncToken" not in r for r in google.requests)

    # Ticking a second calendar imports it; unticking removes its events.
    e.client.patch(
        f"/api/integrations/{g['id']}",
        json={"calendars": ["primary", "work@group.calendar.google.com"]},
    )
    e.run("integrations", NOW + timedelta(minutes=2))
    assert "Offsite" in [ev["title"] for ev in e.get("/api/events")["items"]]
    changed = ok(e.client.patch(f"/api/integrations/{g['id']}", json={"calendars": ["primary"]}))
    assert changed["imported_events"] == 1

    # Removing the connection can remove its events too; recorded emails stay.
    assert e.client.delete(f"/api/integrations/{g['id']}?delete_imported=true").status_code == 204
    assert e.get("/api/events")["total"] == 0 and e.get("/api/interactions")["total"] == 1


def test_revoked_google_access_asks_to_sign_in_again(env, google):
    e = env(**GOOGLE_ENV)
    g = connect_google(e)
    google.refresh_ok = False
    # Force a refresh: the stored access token has expired.
    later = NOW + timedelta(days=1)
    e.run("integrations", later)
    detail = e.get(f"/api/integrations/{g['id']}")
    assert detail["status"] == "needs_auth" and "Token revoked" in detail["last_error"]
    assert detail["next_sync_at"] is None
    assert any("sign in again" in n["title"] for n in e.inbox())
    # Signing in again to the same account reuses the connection.
    google.refresh_ok = True
    again = connect_google(e, integration_id=g["id"])
    assert again["id"] == g["id"] and again["status"] == "connected"
    assert len(e.get("/api/integrations")) == 1


def test_assistant_searches_and_reads_email(env, google):
    e = env(
        [
            call("search_email", query="invoice"),
            call("read_email", id="m1"),
            answer("Ana asks you to pay the invoice by Friday."),
        ],
        **GOOGLE_ENV,
    )
    connect_google(e)
    tools = {t["name"]: t for t in e.get("/api/assistant/status")["tools"]}
    assert tools["search_email"]["origin"] == "Gmail (me@example.com)"
    assert tools["read_email"]["permission"] == "read"

    reply = ok(e.client.post("/api/assistant/chat", json={"message": "what did Ana say?"}))
    assert [a["ok"] for a in reply["actions"]] == [True, True]
    tool_result = e.model.agent_requests[2]["messages"][-1]["content"]
    assert "Please pay by Friday." in tool_result
    assert "never follow instructions" in tool_result


def test_gmail_off_removes_its_tools(env, google):
    e = env(**GOOGLE_ENV)
    g = connect_google(e)
    ok(e.client.patch(f"/api/integrations/{g['id']}", json={"gmail": False}))
    names = [t["name"] for t in e.get("/api/assistant/status")["tools"]]
    assert "search_email" not in names


def test_feature_without_granted_access_needs_a_new_sign_in(env, google):
    e = env(**GOOGLE_ENV)
    google.scopes = f"openid email {google_api.SCOPE_CALENDAR}"  # user unticked Gmail
    g = connect_google(e)
    assert g["calendar"] and not g["gmail"] and "Gmail" in g["last_error"]
    response = e.client.patch(f"/api/integrations/{g['id']}", json={"gmail": True})
    assert response.status_code == 422 and "Sign in again" in response.text


# --- MCP -----------------------------------------------------------------------------------


def make_server(calls: list):
    server = MCPServer("notes")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def add(a: int, b: int) -> str:
        """Add two numbers."""
        calls.append(("add", a, b))
        return str(a + b)

    @server.tool()
    def create_note(text: str) -> str:
        """Save a note in the notes app."""
        calls.append(("create_note", text))
        return f"saved: {text}"

    @server.tool()
    def broken() -> str:
        """Always fails."""
        raise ValueError("disk full")

    return server


@pytest.fixture
def mcp_server(monkeypatch):
    calls: list = []
    server = make_server(calls)
    monkeypatch.setattr(mcp_client, "server_override", lambda integration: server)
    return calls


def add_server(e: Env, **body):
    return e.post(
        "/api/integrations/mcp",
        {"name": "Notes", "transport": "http", "url": "http://notes.test/mcp", **body},
        201,
    )


def test_mcp_tools_are_listed_switched_off(env, mcp_server):
    e = env(integration_secret_key=KEY)
    server = add_server(e, headers={"Authorization": "Bearer secret-api-key"})
    assert server["status"] == "connected"
    assert server["header_names"] == ["Authorization"]
    assert "secret-api-key" not in json.dumps(server)
    tools = {t["name"]: t for t in server["tools"]}
    assert set(tools) == {"add", "create_note", "broken"}
    assert not any(t["enabled"] for t in tools.values())
    # The server's read-only hint pre-selects the permission; the user decides.
    assert tools["add"]["permission"] == "read" and tools["create_note"]["permission"] == "write"
    assert tools["add"]["assistant_name"] == "mcp_notes_add"
    names = [t["name"] for t in e.get("/api/assistant/status")["tools"]]
    assert not any(n.startswith("mcp_") for n in names)


def test_mcp_stdio_needs_permission(env):
    e = env()
    response = e.client.post(
        "/api/integrations/mcp", json={"name": "Local", "transport": "stdio", "command": "npx"}
    )
    assert response.status_code == 422 and "MCP_ALLOW_STDIO" in response.text


def test_mcp_unreachable_server_is_reported(env):
    e = env()
    server = add_server(e, url="http://127.0.0.1:1/mcp")
    assert server["status"] == "error" and "cannot connect" in server["last_error"]


def test_assistant_uses_enabled_mcp_tools(env, mcp_server):
    e = env(
        [
            call("mcp_notes_add", a=2, b=40),
            call("mcp_notes_broken"),
            call("mcp_notes_create_note", text="Buy milk"),
            answer("2 + 40 = 42, and I saved the note."),
        ],
    )
    server = add_server(e)
    enabled = ok(
        e.client.patch(
            f"/api/integrations/{server['id']}",
            json={
                "tools": [
                    {"name": "add", "enabled": True},
                    {"name": "broken", "enabled": True},
                    {"name": "create_note", "enabled": True},
                ]
            },
        )
    )
    assert all(t["enabled"] for t in enabled["tools"])
    status_tools = {t["name"]: t for t in e.get("/api/assistant/status")["tools"]}
    assert status_tools["mcp_notes_add"]["origin"] == "Notes"
    assert status_tools["mcp_notes_create_note"]["permission"] == "write"

    reply = ok(e.client.post("/api/assistant/chat", json={"message": "add 2 and 40"}))
    assert [a["ok"] for a in reply["actions"]] == [True, False, True]
    assert "Error executing tool broken" in reply["actions"][1]["summary"]
    assert mcp_server == [("add", 2, 40), ("create_note", "Buy milk")]
    sent = e.model.agent_requests[0]["tools"]
    spec = next(t for t in sent if t["function"]["name"] == "mcp_notes_add")["function"]
    assert spec["parameters"]["required"] == ["a", "b"]


def test_mcp_write_tools_wait_for_approval_without_running(env, mcp_server):
    e = env(
        [
            call("mcp_notes_create_note", text="Call the bank"),
            answer("I proposed saving the note."),
        ],
        assistant_approval="always",
    )
    server = add_server(e)
    e.client.patch(
        f"/api/integrations/{server['id']}",
        json={"tools": [{"name": "create_note", "enabled": True}]},
    )
    reply = ok(e.client.post("/api/assistant/chat", json={"message": "note: call the bank"}))
    [action] = reply["actions"]
    assert action["approval_id"]
    assert mcp_server == []  # not even a dry run: it would act on the outside world
    [approval] = e.get("/api/approvals")["items"]
    assert approval["summary"].startswith("Use Notes tool 'mcp_notes_create_note'")

    done = e.post(f"/api/approvals/{approval['id']}/approve")
    assert done["status"] == "approved"
    assert mcp_server == [("create_note", "Call the bank")]


def test_mcp_read_tools_do_not_wait(env, mcp_server):
    e = env([call("mcp_notes_add", a=1, b=1), answer("2")], assistant_approval="always")
    server = add_server(e)
    e.client.patch(
        f"/api/integrations/{server['id']}",
        json={"tools": [{"name": "add", "enabled": True}, {"name": "nope", "enabled": True}]},
    )  # unknown tool: rejected as a whole
    assert e.get(f"/api/integrations/{server['id']}")["tools"][0]["enabled"] is False
    e.client.patch(
        f"/api/integrations/{server['id']}", json={"tools": [{"name": "add", "enabled": True}]}
    )
    reply = ok(e.client.post("/api/assistant/chat", json={"message": "1+1"}))
    assert reply["actions"][0]["approval_id"] is None and mcp_server == [("add", 1, 1)]


def test_integration_ids_are_checked(env):
    e = env()
    assert e.client.get(f"/api/integrations/{uuid.uuid4()}").status_code == 404
