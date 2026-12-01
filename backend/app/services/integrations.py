"""Managing integrations: adding, signing in, choosing what to import, syncing.

Only this module and the worker change `integrations` rows. Changes are
recorded in the activity log (entity type "integration"), never with
credentials in them.
"""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, InvalidDataError, NotFoundError
from app.integrations import google as g
from app.integrations import google_sync, secrets
from app.integrations import mcp as mcp_client
from app.models import Integration
from app.models.enums import ActivityAction, Actor, IntegrationKind, IntegrationStatus
from app.schemas.integrations import (
    CalendarChoice,
    GoogleCallback,
    GoogleConnect,
    IntegrationRead,
    IntegrationsInfo,
    IntegrationUpdate,
    McpCreate,
    McpToolRead,
)
from app.services import activity

logger = logging.getLogger(__name__)


def info(settings: Settings) -> IntegrationsInfo:
    return IntegrationsInfo(
        secret_key_set=bool(settings.integration_secret_key),
        google_configured=bool(settings.google_client_id and settings.google_client_secret),
        google_redirect_uri=settings.google_redirect_uri,
        mcp_allow_stdio=settings.mcp_allow_stdio,
        sync_minutes=settings.integration_sync_minutes,
    )


def _audit(
    session: AsyncSession,
    actor: Actor,
    action: ActivityAction,
    integration: Integration,
    summary: str,
    changes: dict[str, Any] | None = None,
) -> None:
    activity.record(
        session,
        actor=actor,
        action=action,
        entity_type="integration",
        entity_id=integration.id,
        summary=summary[:500],
        changes=changes or {},
    )


async def to_read(
    session: AsyncSession, settings: Settings, integration: Integration, *, counts: bool = False
) -> IntegrationRead:
    config = integration.config or {}
    data: dict[str, Any] = {
        "id": integration.id,
        "kind": integration.kind,
        "name": integration.name,
        "enabled": integration.enabled,
        "status": integration.status,
        "account": integration.account,
        "next_sync_at": integration.next_sync_at,
        "last_sync_at": integration.last_sync_at,
        "last_error": integration.last_error,
        "created_at": integration.created_at,
        "updated_at": integration.updated_at,
    }
    if integration.kind == IntegrationKind.google:
        data.update(
            calendar=bool(config.get("calendar")),
            gmail=bool(config.get("gmail")),
            calendars=[CalendarChoice(**c) for c in config.get("calendars") or []],
        )
        if counts:
            n = await google_sync.count_imported(session, integration)
            data.update(imported_events=n["events"], imported_emails=n["emails"])
    else:
        names: dict[str, Any] = {}
        if integration.secret and settings.integration_secret_key:
            try:
                names = secrets.decrypt(settings, integration.secret)
            except secrets.SecretUnreadableError:
                names = {}
        data.update(
            transport=config.get("transport"),
            url=config.get("url"),
            command=config.get("command"),
            args=config.get("args") or [],
            header_names=sorted(names.get("headers") or {}),
            env_names=sorted(names.get("env") or {}),
            tools=[
                McpToolRead(
                    **{k: v for k, v in t.items() if k in McpToolRead.model_fields},
                    assistant_name=mcp_client.tool_slug(integration.name, t["name"]),
                )
                for t in config.get("tools") or []
            ],
        )
    return IntegrationRead(**data)


async def list_integrations(session: AsyncSession) -> list[Integration]:
    rows = await session.scalars(select(Integration).order_by(Integration.created_at))
    return list(rows)


async def get(session: AsyncSession, ident: uuid.UUID, *, lock: bool = False) -> Integration:
    stmt = select(Integration).where(Integration.id == ident)
    if lock:
        stmt = stmt.with_for_update()
    integration = await session.scalar(stmt)
    if integration is None:
        raise NotFoundError(f"integration {ident} not found")
    return integration


# --- Google ----------------------------------------------------------------------------


async def google_start(
    session: AsyncSession, settings: Settings, data: GoogleConnect, now: datetime
) -> tuple[Integration, str]:
    if not data.calendar and not data.gmail:
        raise InvalidDataError("Choose Calendar, Gmail or both")
    g.require_configured(settings)
    if data.integration_id:
        integration = await get(session, data.integration_id, lock=True)
        if integration.kind != IntegrationKind.google:
            raise InvalidDataError("That integration is not a Google connection")
    else:
        integration = Integration(
            kind=IntegrationKind.google,
            name="Google",
            status=IntegrationStatus.pending,
            config={},
            state={},
        )
        session.add(integration)
    pending = g.start_sign_in(
        settings, g.scopes_for(data.calendar, data.gmail), login_hint=integration.account
    )
    stored = secrets.decrypt(settings, integration.secret) if integration.secret else {}
    stored["oauth"] = {"verifier": pending.verifier, "started_at": now.isoformat()}
    integration.secret = secrets.encrypt(settings, stored)
    integration.state = {
        **(integration.state or {}),
        "oauth_state": pending.state,
        "oauth_wants": {"calendar": data.calendar, "gmail": data.gmail},
    }
    await session.flush()
    return integration, pending.url


async def google_finish(
    session: AsyncSession, settings: Settings, data: GoogleCallback, now: datetime
) -> Integration:
    code, state = g.parse_callback(code=data.code, state=data.state, url=data.url)
    integration = await session.scalar(
        select(Integration)
        .where(
            Integration.kind == IntegrationKind.google,
            Integration.state["oauth_state"].astext == state,
        )
        .with_for_update()
    )
    if integration is None:
        raise InvalidDataError(
            "This sign-in link was already used or is unknown. Start again from Integrations."
        )
    stored = secrets.decrypt(settings, integration.secret)
    oauth = stored.pop("oauth", None) or {}
    started = oauth.get("started_at")
    if not oauth.get("verifier") or (
        started and now - datetime.fromisoformat(started) > timedelta(hours=1)
    ):
        raise InvalidDataError("This sign-in has expired. Start again from Integrations.")
    tokens = await g.exchange_code(settings, code, oauth["verifier"], now)
    wants = (integration.state or {}).get("oauth_wants") or {}
    integration.state = {
        k: v
        for k, v in (integration.state or {}).items()
        if k not in ("oauth_state", "oauth_wants")
    }
    integration.secret = secrets.encrypt(settings, tokens)

    google = g.GoogleSession(settings, integration, clock=lambda: now)
    account = ((await google.userinfo()).get("email") or "").lower() or None

    # Signing in to an account that is already connected updates that connection.
    if account:
        other = await session.scalar(
            select(Integration).where(
                Integration.kind == IntegrationKind.google,
                Integration.account == account,
                Integration.id != integration.id,
            )
        )
        if other is not None:
            other.secret = integration.secret
            await session.delete(integration)
            await session.flush()
            integration = other
            google.integration = integration

    granted = set(tokens.get("scopes") or [])
    config = dict(integration.config or {})
    config["calendar"] = bool(wants.get("calendar", True)) and g.SCOPE_CALENDAR in granted
    config["gmail"] = bool(wants.get("gmail", True)) and g.SCOPE_GMAIL in granted
    integration.config = config
    integration.account = account
    integration.name = f"Google ({account})" if account else "Google"
    integration.status = IntegrationStatus.connected
    integration.last_error = None
    integration.enabled = True
    missing = [
        label
        for label, wanted, have in (
            ("Calendar", wants.get("calendar"), config["calendar"]),
            ("Gmail", wants.get("gmail"), config["gmail"]),
        )
        if wanted and not have
    ]
    if missing:
        integration.last_error = (
            f"Google did not grant access to {' and '.join(missing)}. Sign in again and tick "
            "it on the consent screen to use it."
        )
    if config["calendar"]:
        await google_sync.refresh_calendar_list(google, integration)
    integration.next_sync_at = now
    await session.flush()
    _audit(
        session,
        Actor.user,
        ActivityAction.updated,
        integration,
        f"Connected {integration.name}",
        {"calendar": config["calendar"], "gmail": config["gmail"]},
    )
    return integration


async def _apply_google_update(
    session: AsyncSession, settings: Settings, integration: Integration, data: IntegrationUpdate
) -> dict[str, Any]:
    config = dict(integration.config or {})
    changes: dict[str, Any] = {}
    for flag, scope, label in (
        ("calendar", g.SCOPE_CALENDAR, "Calendar"),
        ("gmail", g.SCOPE_GMAIL, "Gmail"),
    ):
        value = getattr(data, flag)
        if value is None or value == bool(config.get(flag)):
            continue
        if value:
            granted = set(secrets.decrypt(settings, integration.secret).get("scopes") or [])
            if scope not in granted:
                raise InvalidDataError(
                    f"This Google connection has no {label} access yet. Use 'Sign in again' "
                    f"with {label} ticked."
                )
        config[flag] = value
        changes[flag] = value
    removed = 0
    if data.calendars is not None:
        wanted = set(data.calendars)
        known = {c["id"] for c in config.get("calendars") or []}
        unknown = wanted - known
        if unknown:
            raise InvalidDataError(f"Unknown calendar: {sorted(unknown)[0]}")
        calendars = []
        tokens = dict((integration.state or {}).get("calendar_sync") or {})
        for c in config.get("calendars") or []:
            selected = c["id"] in wanted
            if c.get("selected") and not selected:
                removed += await google_sync.remove_calendar_events(session, integration, c["id"])
                tokens.pop(c["id"], None)
            calendars.append({**c, "selected": selected})
        config["calendars"] = calendars
        integration.state = {**(integration.state or {}), "calendar_sync": tokens}
        changes["calendars"] = sorted(wanted)
    if config.get("calendar") is False and changes.get("calendar") is False:
        removed += await google_sync.remove_calendar_events(session, integration)
        integration.state = {**(integration.state or {}), "calendar_sync": {}}
    if removed:
        changes["removed_events"] = removed
    integration.config = config
    return changes


# --- MCP --------------------------------------------------------------------------------


async def mcp_create(
    session: AsyncSession, settings: Settings, data: McpCreate, now: datetime
) -> Integration:
    config: dict[str, Any] = {"transport": data.transport, "tools": []}
    if data.transport == "http":
        config["url"] = data.url
    else:
        config["command"] = data.command
        config["args"] = list(data.args)
    mcp_client.check_transport(settings, config)
    secret = {"headers": dict(data.headers), "env": dict(data.env)}
    integration = Integration(
        kind=IntegrationKind.mcp,
        name=data.name,
        status=IntegrationStatus.pending,
        config=config,
        state={},
        secret=secrets.encrypt(settings, secret) if (data.headers or data.env) else None,
    )
    session.add(integration)
    await session.flush()
    _audit(
        session,
        Actor.user,
        ActivityAction.created,
        integration,
        f"Added MCP server '{integration.name}'",
        {k: v for k, v in config.items() if k != "tools"},
    )
    await mcp_refresh(session, settings, integration, now)
    return integration


async def mcp_refresh(
    session: AsyncSession, settings: Settings, integration: Integration, now: datetime
) -> Integration:
    """List the server's tools again. A failure is stored, not raised."""
    try:
        tools = await mcp_client.list_tools(settings, integration)
    except mcp_client.McpConnectionError as exc:
        integration.status = IntegrationStatus.error
        integration.last_error = exc.message
    except (secrets.SecretKeyMissingError, secrets.SecretUnreadableError) as exc:
        integration.status = IntegrationStatus.error
        integration.last_error = exc.message
    else:
        integration.config = {**(integration.config or {}), "tools": tools}
        integration.status = IntegrationStatus.connected
        integration.last_error = None
        integration.last_sync_at = now
    await session.flush()
    return integration


def _apply_mcp_update(
    settings: Settings, integration: Integration, data: IntegrationUpdate
) -> dict[str, Any]:
    config = dict(integration.config or {})
    changes: dict[str, Any] = {}
    reconnect = False
    for key in ("url", "command", "args"):
        value = getattr(data, key)
        if value is not None and value != config.get(key):
            config[key] = list(value) if key == "args" else value
            changes[key] = config[key]
            reconnect = True
    if reconnect:
        mcp_client.check_transport(settings, config)
    if data.headers is not None or data.env is not None:
        stored = secrets.decrypt(settings, integration.secret) if integration.secret else {}
        if data.headers is not None:
            stored["headers"] = dict(data.headers)
            changes["headers"] = sorted(data.headers)
        if data.env is not None:
            stored["env"] = dict(data.env)
            changes["env"] = sorted(data.env)
        integration.secret = secrets.encrypt(settings, stored)
        reconnect = True
    if data.tools is not None:
        by_name = {t["name"]: dict(t) for t in config.get("tools") or []}
        for choice in data.tools:
            tool = by_name.get(choice.name)
            if tool is None:
                raise InvalidDataError(f"This server has no tool named '{choice.name}'")
            if choice.enabled is not None and choice.enabled != tool.get("enabled"):
                tool["enabled"] = choice.enabled
                changes[f"tool {choice.name}"] = "on" if choice.enabled else "off"
            if choice.permission is not None and choice.permission != tool.get("permission"):
                tool["permission"] = choice.permission
                changes[f"tool {choice.name} permission"] = choice.permission
        config["tools"] = sorted(by_name.values(), key=lambda t: t["name"])
    integration.config = config
    if reconnect:
        changes["_reconnect"] = True
    return changes


# --- common ------------------------------------------------------------------------------


async def update(
    session: AsyncSession,
    settings: Settings,
    ident: uuid.UUID,
    data: IntegrationUpdate,
    now: datetime,
) -> Integration:
    integration = await get(session, ident, lock=True)
    changes: dict[str, Any] = {}
    if data.name is not None and data.name != integration.name:
        changes["name"] = [integration.name, data.name]
        integration.name = data.name
    if data.enabled is not None and data.enabled != integration.enabled:
        changes["enabled"] = data.enabled
        integration.enabled = data.enabled
        if data.enabled and integration.kind == IntegrationKind.google:
            integration.next_sync_at = now
    if integration.kind == IntegrationKind.google:
        changes.update(await _apply_google_update(session, settings, integration, data))
        if any(k in changes for k in ("calendar", "gmail", "calendars")):
            integration.next_sync_at = now
    else:
        changes.update(_apply_mcp_update(settings, integration, data))
    reconnect = changes.pop("_reconnect", False)
    if not changes:
        return integration
    await session.flush()
    _audit(
        session,
        Actor.user,
        ActivityAction.updated,
        integration,
        f"Updated integration '{integration.name}': " + ", ".join(sorted(changes)),
        changes,
    )
    if reconnect:
        await mcp_refresh(session, settings, integration, now)
    return integration


async def delete(session: AsyncSession, ident: uuid.UUID, *, delete_imported: bool = False) -> int:
    """Remove a connection (and its stored credentials). Imported events are
    kept unless asked; emails recorded as interactions are always kept."""
    integration = await get(session, ident, lock=True)
    removed = 0
    if delete_imported and integration.kind == IntegrationKind.google:
        removed = await google_sync.remove_calendar_events(session, integration)
    _audit(
        session,
        Actor.user,
        ActivityAction.deleted,
        integration,
        f"Removed integration '{integration.name}'",
        {"kind": integration.kind, "account": integration.account, "removed_events": removed},
    )
    await session.delete(integration)
    await session.flush()
    return removed


async def queue_sync(session: AsyncSession, ident: uuid.UUID, now: datetime) -> Integration:
    integration = await get(session, ident, lock=True)
    if integration.kind != IntegrationKind.google:
        raise InvalidDataError("Only Google connections sync; use 'Refresh tools' for MCP")
    if integration.status in (IntegrationStatus.pending, IntegrationStatus.needs_auth):
        raise ConflictError("Sign in to Google first")
    if not integration.enabled:
        raise ConflictError("This connection is switched off")
    integration.next_sync_at = now
    await session.flush()
    return integration
