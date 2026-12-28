"""The connector over its two transports, with the official MCP client: a real socket for HTTP, a real child process for stdio."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import httpx
import httpx2
import jsonschema
import pytest
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from bookhound import db
from bookhound.config import settings
from bookhound.connector import limits, server
from bookhound.connector.auth import new_token, token_hash
from bookhound.connector.limits import Budgets

from test_connector import reader  # noqa: F401  (the fixture, shared)

CLI = "import sys; from bookhound.cli import app; sys.argv = ['bookhound', 'mcp-serve', '--transport', sys.argv[1]]; app()"
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "bookhound-tests", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {}}
LIST_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"}
LIST_BODY = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": META}}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live(library, reader, monkeypatch):
    """The HTTP connector on a real port, with two project credentials."""
    a, b = new_token()[0], new_token()[0]
    clients = {"project-a": token_hash(a), "project-b": token_hash(b)}
    port = free_port()
    monkeypatch.setattr(settings(), "mcp_port", port)
    app = server.http_app(server.build(), clients=clients, hosts=server.allowed_hosts())
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not srv.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert srv.started, "the connector did not start"
    yield SimpleNamespace(url=f"http://127.0.0.1:{port}/mcp", port=port, token_a=a, token_b=b, server=srv)
    srv.should_exit = True
    thread.join(10)


def raw_list(url: str, headers: dict) -> httpx.Response:
    return httpx.post(url, headers={**LIST_HEADERS, **headers}, json=LIST_BODY, timeout=10)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def over_http(url: str, token: str, action):
    async with httpx2.AsyncClient(headers=bearer(token)) as http:
        async with streamable_http_client(url, http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                return await action(session)


def run_http(live, action, token=None):
    return asyncio.run(over_http(live.url, token or live.token_a, action))


def test_the_official_client_shakes_hands_lists_and_calls_over_http(live):
    async def action(session):
        listed = await session.list_tools()
        result = await session.call_tool("bookhound_find_documents", {"query": "practical retrieval"})
        return listed, result

    listed, result = run_http(live, action)
    assert {t.name for t in listed.tools} == {"bookhound_search_passages", "bookhound_find_documents",
                                             "bookhound_get_document", "bookhound_read_pages"}
    assert not result.is_error
    spec = next(t for t in listed.tools if t.name == "bookhound_find_documents")
    jsonschema.validate(instance=result.structured_content, schema=spec.output_schema)
    assert result.structured_content["documents"][0]["title"] == "Practical Retrieval Systems"


def test_a_refusal_from_the_tools_reaches_the_client_as_a_model_message(live):
    async def action(session):
        return await session.call_tool("bookhound_read_pages", {"document_id": 1, "start_page": 1, "end_page": 9})

    result = run_http(live, action)
    assert result.is_error and "at most 3 pages" in result.content[0].text


def test_no_token_or_a_wrong_token_is_refused(live):
    r = raw_list(live.url, {})
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
    assert raw_list(live.url, bearer("not-a-real-token")).status_code == 401
    assert raw_list(live.url, {"Authorization": f"Basic {live.token_a}"}).status_code == 401
    assert raw_list(live.url, {"Authorization": f"Bearer {live.token_a} {live.token_b}"}).status_code == 401


def test_a_token_in_the_address_is_never_read(live):
    r = httpx.post(f"{live.url}?access_token={live.token_a}", headers=LIST_HEADERS, json=LIST_BODY, timeout=10)
    assert r.status_code == 401


def test_a_valid_token_gets_through(live):
    r = raw_list(live.url, bearer(live.token_a))
    assert r.status_code == 200 and '"tools"' in r.text


def test_a_browser_origin_is_refused_even_with_a_valid_token(live):
    r = raw_list(live.url, {**bearer(live.token_a), "Origin": "https://evil.example"})
    assert r.status_code == 403 and "Origin" in r.text


def test_a_host_that_is_not_this_machine_is_refused(live):
    r = raw_list(live.url, {**bearer(live.token_a), "Host": "evil.example"})
    assert r.status_code == 421 and "Host" in r.text


def test_the_loopback_host_names_are_accepted(live):
    assert raw_list(live.url, {**bearer(live.token_a), "Host": f"localhost:{live.port}"}).status_code == 200
    assert raw_list(live.url, {**bearer(live.token_a), "Host": f"127.0.0.1:{live.port}"}).status_code == 200


def test_the_socket_listens_on_loopback_only(live):
    assert live.server.servers[0].sockets[0].getsockname()[0] == "127.0.0.1"


def test_each_project_has_its_own_allowance(live, monkeypatch):
    monkeypatch.setattr(settings(), "mcp_calls_per_minute", 2)
    monkeypatch.setattr(limits, "BUDGETS", Budgets())

    async def three_calls(session):
        messages = []
        for _ in range(3):
            r = await session.call_tool("bookhound_get_document", {"document_id": 1})
            messages.append(r.content[0].text)
        return messages

    a = run_http(live, three_calls, token=live.token_a)
    assert ["Too many calls" in m for m in a] == [False, False, True]
    b = run_http(live, three_calls, token=live.token_b)
    assert ["Too many calls" in m for m in b] == [False, False, True]  # project-b had its own two calls


def test_a_withdrawn_project_is_refused_at_once_on_restart(library, reader):
    """Withdrawal is an entry removed from MCP_CLIENTS and a restart. A new app built without it refuses its token."""
    gone, kept = new_token()[0], new_token()[0]
    app = server.http_app(server.build(), clients={"project-b": token_hash(kept)}, hosts=server.allowed_hosts())
    from starlette.testclient import TestClient
    with TestClient(app, base_url=f"http://127.0.0.1:{settings().mcp_port}") as c:
        assert c.post("/mcp", headers={**LIST_HEADERS, **bearer(gone)}, json=LIST_BODY).status_code == 401
        assert c.post("/mcp", headers={**LIST_HEADERS, **bearer(kept)}, json=LIST_BODY).status_code == 200


def child_env(**extra) -> dict:
    env = dict(os.environ)
    env |= {"MCP_SERVER": "on", "MCP_USER": "me"}
    env |= extra
    return env


def test_stdio_handshake_lists_and_calls_through_a_child_process(library, monkeypatch):
    env = child_env()

    async def session_over_stdio():
        params = StdioServerParameters(command=sys.executable, args=["-c", CLI, "stdio"], env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                result = await session.call_tool("bookhound_search_passages", {"query": "reciprocal rank fusion"})
                return listed, result

    listed, result = asyncio.run(session_over_stdio())
    assert len(listed.tools) == 4
    assert not result.is_error and result.structured_content["passages"]
    spec = next(t for t in listed.tools if t.name == "bookhound_search_passages")
    jsonschema.validate(instance=result.structured_content, schema=spec.output_schema)


def test_stdio_refuses_to_start_while_off(library):
    done = subprocess.run([sys.executable, "-c", CLI, "stdio"], env=child_env(MCP_SERVER="off"),
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 1 and "MCP_SERVER=on" in done.stderr
    assert done.stdout == ""


def test_http_refuses_to_start_without_a_credential(library):
    done = subprocess.run([sys.executable, "-c", CLI, "http"], env=child_env(MCP_CLIENTS=""),
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 1 and "MCP_CLIENTS" in done.stderr
    assert done.stdout == ""


def test_stdio_logs_go_to_stderr_not_the_protocol(library):
    """The first line on stdout must be the protocol's, or a client could not read the server at all."""
    done = subprocess.run([sys.executable, "-c", CLI, "stdio"], env=child_env(MCP_SERVER="off"),
                          capture_output=True, text=True, timeout=120)
    assert done.stdout == "" and "mcp" not in done.stdout


def test_the_database_session_of_the_child_refuses_writes(library):
    code = ("import sys; from bookhound import db, tracing; from bookhound.connector import server; "
            "server.check_settings('stdio'); db.read_only(True); tracing.keep_local(True); "
            "print(db.one('SHOW transaction_read_only')['transaction_read_only'])")
    done = subprocess.run([sys.executable, "-c", code], env=child_env(), capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and done.stdout.strip() == "on", done.stderr[-400:]
