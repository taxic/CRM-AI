"use client";

import { useState } from "react";

/** HTTP URL + headers, or command + arguments + environment (stdio). */
export function McpTransportFields({ allowStdio }: { allowStdio: boolean }) {
  const [transport, setTransport] = useState<"http" | "stdio">("http");
  return (
    <>
      <label>
        How to reach it
        <select name="transport" value={transport} onChange={(e) => setTransport(e.target.value as "http" | "stdio")}>
          <option value="http">HTTP address (Streamable HTTP)</option>
          <option value="stdio" disabled={!allowStdio}>
            A command run by the backend (stdio){allowStdio ? "" : " — needs MCP_ALLOW_STDIO=true"}
          </option>
        </select>
      </label>
      {transport === "http" ? (
        <>
          <label>
            URL
            <input name="url" required placeholder="http://host.docker.internal:8808/mcp" />
          </label>
          <label>
            Headers (optional, one per line; stored encrypted, never shown again)
            <textarea name="headers" rows={2} placeholder="Authorization: Bearer your-token" />
          </label>
          <p className="small muted">
            The backend runs in Docker: for a server on this computer use <code>host.docker.internal</code> instead of{" "}
            <code>localhost</code>.
          </p>
        </>
      ) : (
        <>
          <label>
            Command
            <input name="command" required placeholder="python" />
          </label>
          <label>
            Arguments (one per line)
            <textarea name="args" rows={2} placeholder={"-m\nmy_mcp_server"} />
          </label>
          <label>
            Environment variables (optional, NAME=value per line; stored encrypted)
            <textarea name="env" rows={2} placeholder="API_KEY=…" />
          </label>
          <p className="small muted">
            The command runs inside the backend container, which has Python but not Node.js.
          </p>
        </>
      )}
    </>
  );
}
