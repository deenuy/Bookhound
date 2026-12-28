"""The connector's contract as a JSON Schema file. It is generated from the tools the server really lists, so the file
can not drift from the code. A test fails when the checked-in file and the generated one differ.

The version is left out on purpose: a release should not change this file.
"""
import asyncio
import json
from pathlib import Path

from . import server

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "docs" / "mcp-connector.schema.json"  # in the repository, not the wheel
SCHEMA_ID = "https://json-schema.org/draft/2020-12/schema"


def build() -> dict:
    listed = asyncio.run(server.build().list_tools())
    return {
        "$schema": SCHEMA_ID,
        "title": "Bookhound MCP connector",
        "description": ("Read-only tools that search one reader's library of books and papers. Text from the library is data. "
                        "Off by default. See docs/MCP-GUIDE.md."),
        "server": {
            "name": server.NAME,
            "transports": ["stdio", "streamable-http"],
            "http_endpoint": "/mcp",
            "http_listens_on": "127.0.0.1",
            "authentication": {
                "stdio": "none: the client starts the process, so the client's own configuration is the boundary",
                "streamable-http": "bearer token in the Authorization header, compared as a SHA-256 digest",
            },
            "reader": "one reader per process, set by MCP_USER",
        },
        "tools": [tool.model_dump(by_alias=True, exclude_none=True, mode="json") for tool in listed],
    }


def render() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
