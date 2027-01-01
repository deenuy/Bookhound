"""Credentials for the HTTP form: one per project, hashed, and separately revocable.

Settings hold MCP_CLIENTS, one `name:SHA-256` entry for each project. The token itself is shown once by
`bookhound mcp-token --name` and never stored, so a copy of .env does not reveal it. Removing an entry and restarting
the connector withdraws that project's access, and no other project is affected.

A token is taken from the Authorization header only. A token in the address is never read, because addresses are
written to logs, histories and proxies. A token is never logged, and it is never sent on to anything else.
"""
import hashlib
import re
import secrets
from contextvars import ContextVar

from starlette.responses import JSONResponse

from .. import log

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_HEX = re.compile(r"[0-9a-f]{64}")
# Which credential the request came with. Each tool call uses its own allowance, so one project can not use up another's.
CALLER: ContextVar[str] = ContextVar("bookhound_mcp_caller", default="local")
# The ids under which the calling app keeps its own turn and trace, from `_meta` of the call. Only for the record, and never used to decide anything.
SENT: ContextVar[tuple[str | None, str | None]] = ContextVar("bookhound_mcp_sent", default=(None, None))
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_log = log.get()


def ids(meta: object) -> tuple[str | None, str | None]:
    """(turn_id, trace_id). Anything that does not look like an id counts as not sent."""
    get = meta.get if isinstance(meta, dict) else lambda _: None
    return tuple(v if isinstance(v := get(k), str) and _ID.fullmatch(v) else None for k in ("turn_id", "trace_id"))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> tuple[str, str]:
    """A new token and its hash. The token is shown once and never stored."""
    token = secrets.token_urlsafe(32)
    return token, token_hash(token)


def parse_clients(text: str) -> dict[str, str]:
    """MCP_CLIENTS as {name: hash}. Refuses a bad entry without repeating its hash."""
    clients: dict[str, str] = {}
    for entry in (e.strip() for e in text.split(",")):
        if not entry:
            continue
        name, _, digest = entry.partition(":")
        if not NAME.fullmatch(name) or not _HEX.fullmatch(digest):
            raise ValueError(f"A credential entry for '{name[:40]}' is not name:SHA-256. Make it with `bookhound mcp-token --name`.")
        if name in clients:
            raise ValueError(f"The credential name '{name}' is used twice. Each project needs its own name.")
        clients[name] = digest
    return clients


class BearerAuth:
    """An ASGI wrapper. A request reaches the MCP app only with one project's token in its Authorization header."""

    def __init__(self, app, clients: dict[str, str]):
        self.app, self.clients = app, clients

    def identify(self, presented: str) -> str | None:
        digest = token_hash(presented)
        found = None
        for name, expected in self.clients.items():  # every entry is compared, so timing does not show which one matched
            if secrets.compare_digest(digest, expected):
                found = name
        return found

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":  # lifespan events pass through
            return await self.app(scope, receive, send)
        headers = [v for k, v in scope["headers"] if k == b"authorization"]
        scheme, _, presented = (headers[0].decode("latin-1") if len(headers) == 1 else "").partition(" ")
        name = self.identify(presented.strip()) if scheme.lower() == "bearer" and presented.strip() else None
        if name is None:
            _log.warning("mcp.refused", reason="auth", status=401, route="/mcp", method=scope["method"])
            response = JSONResponse({"error": "A bearer token is needed. Send it in the Authorization header."}, 401,
                                    {"WWW-Authenticate": 'Bearer realm="bookhound"'})
            return await response(scope, receive, send)
        marker = CALLER.set(name)
        try:
            return await self.app(scope, receive, send)
        finally:
            CALLER.reset(marker)
