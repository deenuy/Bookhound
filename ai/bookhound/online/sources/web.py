"""Web search through an MCP server that you run: searxNcrawl, which searches with SearXNG. Optional: used only when
WEB_SEARCH_MCP_URL is set and `web` is listed in ONLINE_SOURCES.

Only one tool is ever called, `search`, and only for titles and short texts. It is never asked to open the pages: that starts
a browser for each one, and the server may be shared with other projects. What comes back is written by strangers. It is data,
is cut to size, and can name a book and nothing else: see `read_names` in graph.py.
"""
import json
from urllib.parse import urlencode, urlsplit

from ... import log
from ...config import settings
from .. import safe_http
from ..errors import BadResponse, NotSetUp, OnlineError, RateLimited
from ..isbn import find
from ..limits import pace
from ..mcp import Client
from ..model import Book, safe_link
from ..query import Query
from ..text import clean

_log = log.get()

ID = "web"
NAME = "Web search"
INTERVAL = 0.6     # seconds between two searches, because the public search engines see one visitor
TOOL = "search"
LOCAL = ("127.0.0.1", "localhost", "::1")
TIMEOUT = 6.0
MCP_TIMEOUT = 4.0   # a search takes about a second. After this the search engine is asked directly, inside the time for all sources
RESULTS = 10
WEB = True         # answers with pages, and not with books


def configured() -> tuple[bool, str]:
    urls = [u.strip() for u in (settings().web_search_mcp_url, settings().searxng_url) if u.strip()]
    if not urls:
        return False, "Not set up. Add WEB_SEARCH_MCP_URL to the settings file to use it."
    if any(urlsplit(u).scheme != "https" and urlsplit(u).hostname not in LOCAL for u in urls):
        return False, "Not set up. The address of the web search must start with https, or be on this computer."
    return True, ""


def search(query: Query, limit: int) -> list[Book]:
    ok, why = configured()
    if not ok:
        raise NotSetUp(why)
    pace(ID, INTERVAL)
    if not settings().web_search_mcp_url.strip():
        return _directly(query)
    try:
        return _through_mcp(query)
    except OnlineError as e:
        if not settings().searxng_url.strip() or isinstance(e, RateLimited):
            raise
        _log.info("online.search", source=ID, outcome="fallback", count=0, code=e.code)
        return _directly(query)


def _engines() -> list[str]:
    return [e.strip() for e in settings().web_search_engines.split(",") if e.strip()]


def _directly(query: Query) -> list[Book]:
    """SearXNG without the MCP server, which only passes the search on to it."""
    url = settings().searxng_url.strip().rstrip("/")
    asked = {"q": query.text, "format": "json", "language": "en"} | ({"engines": ",".join(_engines())} if _engines() else {})
    _, _, data = safe_http.call("GET", f"{url}/search?{urlencode(asked)}", hosts={(urlsplit(url).hostname or "").lower()}, accept={"application/json"},
                                max_bytes=2_000_000, timeout=TIMEOUT, allow_private=True, follow=False, purpose="web_search")
    return parse(data.decode("utf-8", "replace"))


def _through_mcp(query: Query) -> list[Book]:
    s = settings()
    client = Client(s.web_search_mcp_url.strip(), s.web_search_key, allow_private=True, timeout=MCP_TIMEOUT)
    client.start()
    if TOOL not in client.tool_names():
        raise NotSetUp("The web search does not offer its search tool. Check the server version.")
    asked = {"query": query.text, "max_results": RESULTS, "max_retries": 1}
    if engines := _engines():
        asked["engines"] = engines
    return parse(client.call_tool(TOOL, asked))


def parse(text: str) -> list[Book]:
    """Title, address and short text of each result. Anything else in the answer is dropped."""
    try:
        items = json.loads(text)["results"]
    except (ValueError, KeyError, TypeError) as e:
        raise BadResponse() from e
    if not isinstance(items, list):
        raise BadResponse()
    pages = []
    for item in items[:RESULTS]:
        if not isinstance(item, dict):
            continue
        link, title = safe_link(str(item.get("url") or "")), clean(str(item.get("title") or ""), 300)
        if link and title:
            words = clean(str(item.get("content") or ""), 700)
            pages.append(Book(title=title, description=words, link=link, kind="web", source=ID, source_name=NAME, isbns=find(f"{title} {words}")))
    return pages
