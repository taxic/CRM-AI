"""MCP client: let the assistant use tools from Model Context Protocol servers.

A server is registered as an integration with either

    transport "http"   a Streamable HTTP endpoint (e.g. http://host:port/mcp),
                       optionally with headers such as an API key, or
    transport "stdio"  a command started inside the backend container, which
                       speaks MCP over stdin/stdout. Only with MCP_ALLOW_STDIO.

Its tools are listed when it is added (and on "Refresh tools") and stored in
the integration's config. Every tool starts switched OFF. The user switches on
the ones the assistant may use, and marks each one read or write:

    read   runs automatically
    write  follows the approval rules of the app's own write tools
           (ASSISTANT_APPROVAL); a held call is never run as a dry run,
           because it would act on the outside world

A server's own "read-only" hint only pre-selects read or write; it is a hint
from the server, not a guarantee, so the user decides.

Each call opens a fresh connection (connect, call, close). That is slower than
keeping connections open, but needs no background process and survives
servers restarting. Results are passed to the model as untrusted text.
"""

import json
import logging
import re
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

import anyio
import httpx2
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from app.core.config import Settings
from app.core.errors import AppError, InvalidDataError
from app.integrations import secrets
from app.models import Integration

logger = logging.getLogger(__name__)

# Tests point this at an in-process server: (integration) -> server object.
server_override: Callable[[Integration], Any] | None = None


class McpConnectionError(AppError):
    status_code = 502
    code = "mcp_error"


def tool_slug(server_name: str, tool_name: str) -> str:
    """A tool name every model accepts: mcp_<server>_<tool>, [a-z0-9_], <= 64 chars."""
    clean = lambda v: re.sub(r"[^a-z0-9]+", "_", v.lower()).strip("_")  # noqa: E731
    return f"mcp_{clean(server_name)[:20]}_{clean(tool_name)}"[:64].rstrip("_")


def check_transport(settings: Settings, config: dict[str, Any]) -> None:
    transport = config.get("transport")
    if transport == "http":
        url = (config.get("url") or "").strip()
        if not re.match(r"^https?://", url):
            raise InvalidDataError(
                "An HTTP MCP server needs a URL starting with http:// or https://"
            )
    elif transport == "stdio":
        if not settings.mcp_allow_stdio:
            raise InvalidDataError(
                "Command (stdio) MCP servers are turned off. They run inside the backend "
                "container with its permissions; set MCP_ALLOW_STDIO=true to allow them, "
                "or use an HTTP server."
            )
        if not (config.get("command") or "").strip():
            raise InvalidDataError("A command (stdio) MCP server needs a command to run")
    else:
        raise InvalidDataError("transport must be 'http' or 'stdio'")


@asynccontextmanager
async def connect(settings: Settings, integration: Integration):
    """An initialised MCP client session for this server."""
    if server_override is not None:
        async with Client(server_override(integration)) as client:
            yield client
        return
    config = integration.config or {}
    secret = secrets.decrypt(settings, integration.secret) if integration.secret else {}
    check_transport(settings, config)
    timeout = settings.integration_timeout_seconds
    if config["transport"] == "http":
        http = httpx2.AsyncClient(
            headers=secret.get("headers") or {},
            timeout=httpx2.Timeout(timeout, read=max(timeout, 60)),
        )
        async with http:
            async with Client(
                streamable_http_client(config["url"].strip(), http_client=http),
                read_timeout_seconds=timeout,
            ) as client:
                yield client
    else:
        params = StdioServerParameters(
            command=config["command"].strip(),
            args=[str(a) for a in config.get("args") or []],
            env=secret.get("env") or None,
        )
        async with Client(params, read_timeout_seconds=timeout) as client:
            yield client


def _problem(exc: BaseException) -> str:
    if isinstance(exc, MCPError):
        return f"the server answered with an error: {exc.error.message}"
    if isinstance(exc, BaseExceptionGroup):
        return _problem(exc.exceptions[0])
    if isinstance(exc, TimeoutError):
        return "the server did not answer in time"
    if isinstance(exc, (httpx2.HTTPError, OSError)):
        return f"cannot connect ({exc.__class__.__name__}: {exc})"[:300]
    if isinstance(exc, AppError):
        return exc.message
    return f"{exc.__class__.__name__}: {exc}"[:300]


async def list_tools(settings: Settings, integration: Integration) -> list[dict[str, Any]]:
    """The server's tools, merged with the user's choices for tools seen before."""
    known = {t["name"]: t for t in (integration.config or {}).get("tools") or []}
    found: list[Any] = []
    try:
        with anyio.fail_after(settings.integration_timeout_seconds * 2):
            async with connect(settings, integration) as client:
                cursor = None
                for _ in range(20):
                    page = await client.list_tools(cursor=cursor)
                    found.extend(page.tools)
                    cursor = page.next_cursor
                    if not cursor:
                        break
    except Exception as exc:  # noqa: BLE001 - reported to the user
        raise McpConnectionError(f"MCP server '{integration.name}': {_problem(exc)}") from exc
    out = []
    for tool in found:
        hint = bool(tool.annotations and tool.annotations.read_only_hint)
        previous = known.get(tool.name)
        out.append(
            {
                "name": tool.name,
                "description": (tool.description or "").strip()[:1000],
                "input_schema": tool.input_schema or {"type": "object", "properties": {}},
                "read_only_hint": hint,
                "enabled": previous["enabled"] if previous else False,
                "permission": previous["permission"] if previous else ("read" if hint else "write"),
            }
        )
    return sorted(out, key=lambda t: t["name"])


def _content_text(result: Any, limit: int) -> str:
    parts: list[str] = []
    for block in result.content or []:
        kind = getattr(block, "type", None)
        if kind == "text":
            parts.append(block.text)
        elif kind == "resource_link":
            parts.append(f"[link: {getattr(block, 'uri', '')}]")
        elif kind == "resource":
            resource = getattr(block, "resource", None)
            uri = getattr(resource, "uri", "")
            parts.append(getattr(resource, "text", None) or f"[resource {uri}]")
        else:
            parts.append(f"[{kind} content not shown]")
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False, default=str))
    text = "\n".join(parts).strip() or "(no output)"
    if len(text) > limit:
        text = text[:limit] + f"\n[... cut: {len(text) - limit} more characters]"
    return text


async def call_tool(
    settings: Settings, integration: Integration, tool: str, arguments: dict[str, Any]
) -> tuple[bool, str]:
    """(ok, text). A tool that reports an error returns ok=False with its message."""
    try:
        with anyio.fail_after(settings.integration_timeout_seconds * 2):
            async with connect(settings, integration) as client:
                result = await client.call_tool(tool, arguments)
    except Exception as exc:  # noqa: BLE001 - reported to the model and the user
        raise McpConnectionError(f"MCP server '{integration.name}': {_problem(exc)}") from exc
    return not result.is_error, _content_text(result, settings.mcp_max_result_chars)
