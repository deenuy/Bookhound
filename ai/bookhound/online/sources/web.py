"""Web search through an MCP server that you run: searxNcrawl, which searches with SearXNG. Optional: used only when
WEB_SEARCH_MCP_URL is set and `web` is listed in ONLINE_SOURCES.

Only one tool is ever called, `search`, and only for titles and short texts. It is never asked to open the pages: that starts
a browser for each one, and the server may be shared with other projects. What comes back is written by strangers. It is data,
is cut to size, and can name a book and nothing else: see `read_names` in graph.py.
"""
import json
from urllib.parse import urlsplit

from ...config import settings
from ..errors import BadResponse, NotSetUp
from ..isbn import find
from ..limits import pace
from ..mcp import Client
from ..model import Book, safe_link
from ..query import Query
from ..text import clean

ID = "web"
NAME = "Web search"
INTERVAL = 0.6     # seconds between two searches, because the public search engines see one visitor
TOOL = "search"
LOCAL = ("127.0.0.1", "localhost", "::1")
TIMEOUT = 8.0
RESULTS = 10
WEB = True         # answers with pages, and not with books


def configured() -> tuple[bool, str]:
    url = settings().web_search_mcp_url.strip()
    if not url:
        return False, "Not set up. Add WEB_SEARCH_MCP_URL to the settings file to use it."
    p = urlsplit(url)
    if p.scheme != "https" and p.hostname not in LOCAL:
        return False, "Not set up. The address of the web search must start with https, or be on this computer."
    return True, ""


def search(query: Query, limit: int) -> list[Book]:
    ok, why = configured()
    if not ok:
        raise NotSetUp(why)
    s = settings()
    pace(ID, INTERVAL)
    client = Client(s.web_search_mcp_url.strip(), s.web_search_key, allow_private=True, timeout=TIMEOUT)
    client.start()
    if TOOL not in client.tool_names():
        raise NotSetUp("The web search does not offer its search tool. Check the server version.")
    asked = {"query": query.text, "max_results": RESULTS, "max_retries": 1}
    if engines := [e.strip() for e in s.web_search_engines.split(",") if e.strip()]:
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
