"""What the MCP connector has for the record, on its way to the tables `mcp_calls` and `egress_log`.

The connector's sessions are read-only at the database itself, and they stay so. It leaves each thing as one small file in the data folder, and the
worker, which may write, makes the row. A file is complete as soon as it has its name, so nothing is read half written and nothing is lost in a crash.
"""
import json
import os
import uuid
from pathlib import Path

from .config import settings


def folder() -> Path:
    return settings().data_dir / "mcp-calls"


def drop(kind: str, what: dict) -> None:
    folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    name = str(uuid.uuid4())
    part = folder() / f"{name}.part"
    with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(what | {"id": name, "kind": kind}, f, ensure_ascii=False)
    part.rename(folder() / f"{name}.json")


def waiting() -> list[Path]:
    return sorted(folder().glob("*.json"))
