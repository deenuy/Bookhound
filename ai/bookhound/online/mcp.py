"""The smallest MCP client that does the job: JSON-RPC over Streamable HTTP, for the calls a read-only search needs.

It can start a session, list the tools a server offers, and call one. Nothing else is implemented, so no other
tool can be reached from here. Every request goes through safe_http, as every other outbound call does.
"""
import json
from urllib.parse import urlsplit

from . import safe_http
from .errors import BadResponse, Unavailable

PROTOCOL = "2025-06-18"
MAX_BYTES = 2_000_000


class Client:
    def __init__(self, url: str, token: str, *, allow_private: bool, timeout: float, transport=None):
        self.url, self.token, self.allow_private, self.timeout, self.transport = url, token, allow_private, timeout, transport
        self.hosts = {(urlsplit(url).hostname or "").lower()}
        self.session = ""
        self._next_id = 1

    def _post(self, method: str, params: dict | None = None, notify: bool = False):
        body: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            body["id"] = self._next_id
            self._next_id += 1
        headers = {"mcp-protocol-version": PROTOCOL}
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        if self.session:
            headers["mcp-session-id"] = self.session
        _, heads, data = safe_http.call("POST", self.url, hosts=self.hosts, accept={"application/json", "text/event-stream"},
                                        max_bytes=MAX_BYTES, timeout=self.timeout, headers=headers, body=body,
                                        allow_private=self.allow_private, follow=False, transport=self.transport, purpose="web_search")
        self.session = heads.get("mcp-session-id", self.session)
        if notify or not data:
            return None
        message = _message(heads.get("content-type", ""), data, body.get("id"))
        if "error" in message:
            raise Unavailable("The web search service returned an error. Try again later.")
        return message.get("result")

    def start(self) -> None:
        result = self._post("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "bookhound", "version": "1"}})
        if not isinstance(result, dict):
            raise BadResponse()
        self._post("notifications/initialized", notify=True)

    def tool_names(self) -> set[str]:
        result = self._post("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise BadResponse()
        return {str(t.get("name")) for t in tools if isinstance(t, dict)}

    def call_tool(self, name: str, arguments: dict) -> str:
        """The text of the first text part of the answer. The text is data and is never run."""
        result = self._post("tools/call", {"name": name, "arguments": arguments})
        if not isinstance(result, dict) or result.get("isError"):
            raise Unavailable("The web search service could not answer. Try again later.")
        parts = [p.get("text", "") for p in result.get("content", []) if isinstance(p, dict) and p.get("type") == "text"]
        return parts[0] if parts else ""


def _message(ctype: str, data: bytes, want_id) -> dict:
    """A plain JSON answer, or the event in a server-sent stream that carries our id."""
    try:
        if "event-stream" in ctype:
            for line in data.decode("utf-8", "replace").splitlines():
                if line.startswith("data:"):
                    msg = json.loads(line[5:].strip())
                    if isinstance(msg, dict) and msg.get("id") == want_id:
                        return msg
            raise BadResponse()
        msg = json.loads(data)
    except ValueError as e:
        raise BadResponse() from e
    if not isinstance(msg, dict):
        raise BadResponse()
    return msg
