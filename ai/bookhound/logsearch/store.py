"""The OpenSearch side of the log search: one index for each UTC day, bulk writes and retention.

Retention deletes whole daily indices, and only an index whose name matches the strict pattern and parses as a real
date. No wildcard is ever used to delete. OpenSearch is used with no plugins, so there is no index lifecycle policy.
"""
import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx

TEMPLATE = json.loads((Path(__file__).with_name("template.json")).read_text())
# The one prefix of every name Bookhound writes. The api reads the same file. A shared server holds other projects too,
# so nothing outside this prefix is ever written, searched or deleted.
PREFIX = json.loads((Path(__file__).with_name("contract.json")).read_text())["prefix"]
ALIAS = PREFIX
NAME = re.compile(rf"^{re.escape(PREFIX)}-(\d{{4}})\.(\d{{2}})\.(\d{{2}})$")
PROPERTIES = frozenset(TEMPLATE["template"]["mappings"]["properties"])  # the only keys a document may carry
MAPPING = {"aliases": {ALIAS: {}}, "settings": TEMPLATE["template"]["settings"], "mappings": TEMPLATE["template"]["mappings"]}


class Unavailable(Exception):
    """OpenSearch did not answer, or answered with a server error. The lines are kept and sent again later."""


def index_name(day: date) -> str:
    return f"{PREFIX}-{day:%Y.%m.%d}"


def index_day(name: str) -> date | None:
    """The day of a daily index, or None for any name that is not one. Used before any index is deleted."""
    m = NAME.match(name)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def oldest_kept(today: date, days: int) -> date:
    """The first day kept. With 45 days, today and the 44 days before it are kept."""
    return today - timedelta(days=days - 1)


def expired(names: list[str], today: date, days: int) -> list[str]:
    """Names of the daily indices that are older than the limit. Anything else in the list is left alone."""
    first = oldest_kept(today, days)
    out = []
    for name in names:
        day = index_day(name)
        if day is not None and day < first:
            out.append(name)
    return out


class Store:
    def __init__(self, url: str, client: httpx.Client | None = None):
        self.url = url.rstrip("/")
        self.http = client or httpx.Client(base_url=self.url, timeout=httpx.Timeout(30.0, connect=2.0))
        self.known: set[str] = set()

    def _call(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            res = self.http.request(method, path, **kw)
        except httpx.HTTPError as err:
            raise Unavailable(type(err).__name__) from err
        if res.status_code >= 500:
            raise Unavailable(f"http {res.status_code}")
        return res

    def version(self) -> str | None:
        res = self._call("GET", "/")
        return res.json().get("version", {}).get("number") if res.status_code == 200 else None

    def put_template(self) -> None:
        body = {"index_patterns": [f"{PREFIX}-*"], "priority": 100, "template": MAPPING}
        res = self._call("PUT", f"/_index_template/{PREFIX}", json=body)
        if res.status_code >= 400:
            raise Unavailable(f"template {res.status_code}")

    def ensure_index(self, name: str) -> None:
        """Creates a daily index with the mapping, once. The template would do it too, but an index made without it is dynamic, so the shipper makes it itself."""
        if name in self.known:
            return
        res = self._call("PUT", f"/{name}", json=MAPPING)
        if res.status_code < 300 or res.json().get("error", {}).get("type") == "resource_already_exists_exception":
            self.known.add(name)
            return
        raise Unavailable(f"index {res.status_code}")

    def bulk(self, actions: list[tuple[str, str, dict]], retry: bool = True) -> tuple[int, int]:
        """Writes (index, id, document) triples. Returns (accepted, rejected). A document the mapping refuses is rejected, not retried.
        An index that was deleted while the shipper ran is made again and the batch is sent once more. A resend is safe, because each id is the hash of its line."""
        if any(NAME.match(idx) is None for idx, _, _ in actions):
            raise ValueError("only daily log indices are written")  # a name from anywhere else would reach another project's data
        body = "".join(json.dumps({"index": {"_index": idx, "_id": doc_id}}) + "\n" + json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n" for idx, doc_id, doc in actions)
        res = self._call("POST", "/_bulk", content=body.encode(), headers={"content-type": "application/x-ndjson"})
        if res.status_code >= 400:
            raise Unavailable(f"bulk {res.status_code}")
        rejected, missing = 0, set()
        if res.json().get("errors"):
            for (idx, _, _), item in zip(actions, res.json()["items"]):
                result = item["index"]
                status = result.get("status", 500)
                if result.get("error", {}).get("type") == "index_not_found_exception":
                    missing.add(idx)
                elif status == 429 or status >= 500:
                    raise Unavailable(f"bulk item {status}")
                elif status >= 400:
                    rejected += 1
        if missing and retry:
            for name in missing:
                self.known.discard(name)
                self.ensure_index(name)
            return self.bulk(actions, retry=False)
        return len(actions) - rejected, rejected

    def daily_indices(self) -> list[str]:
        res = self._call("GET", f"/_cat/indices/{PREFIX}-*", params={"format": "json", "h": "index"})
        return [row["index"] for row in res.json()] if res.status_code == 200 else []

    def delete_daily(self, name: str) -> bool:
        """Deletes one index by its exact name, and only when the name is a daily index of this service."""
        if index_day(name) is None:
            raise ValueError("not a daily log index")
        res = self._call("DELETE", f"/{name}")
        return res.status_code == 200

    def prune(self, today: date, days: int) -> list[str]:
        """Deletes every daily index older than the limit. Returns the names that were deleted."""
        gone = []
        for name in expired(self.daily_indices(), today, days):
            if self.delete_daily(name):
                gone.append(name)
                self.known.discard(name)
        return gone


def today_utc() -> date:
    return datetime.now(UTC).date()
