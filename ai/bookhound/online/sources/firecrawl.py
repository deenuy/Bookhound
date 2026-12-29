"""Firecrawl, through its MCP server. Optional: it is used only when FIRECRAWL_MCP_URL is set and it is listed in ONLINE_SOURCES.

It covers what the book APIs do not know: web pages about a title, a publisher's page or a shop. It returns links and
short text, never covers. Only one tool is ever called, firecrawl_search. Its answer is web text, which is data:
it is read into fixed fields and cut to size. The local model reads it only to name the books in it.

Hosted: https://mcp.firecrawl.dev/v2/mcp with FIRECRAWL_API_KEY. Self-hosted: any address you run, which may be on
this computer. Search costs credits on the hosted service, see the guide.
"""
import json
from urllib.parse import urlsplit

from ...config import settings
from ..errors import BadResponse, NotSetUp
from ..isbn import find
from ..mcp import Client
from ..model import Book, safe_link
from ..query import Query
from ..text import clean

ID = "firecrawl"
NAME = "Firecrawl web search"
INTERVAL = 1.0
TOOL = "firecrawl_search"
HOSTED = "mcp.firecrawl.dev"
LOCAL = ("127.0.0.1", "localhost", "::1")
TIMEOUT = 12.0
WEB = True         # answers with pages, and not with books


def configured() -> tuple[bool, str]:
    s = settings()
    url = s.firecrawl_mcp_url.strip()
    if not url:
        return False, "Not set up. Add FIRECRAWL_MCP_URL to the settings file to use it."
    p = urlsplit(url)
    if p.scheme != "https" and p.hostname not in LOCAL:
        return False, "Not set up. The Firecrawl address must start with https, or be on this computer."
    if p.hostname == HOSTED and not s.firecrawl_api_key:
        return False, "Not set up. The hosted Firecrawl needs FIRECRAWL_API_KEY in the settings file."
    return True, ""


def search(query: Query, limit: int) -> list[Book]:
    ok, why = configured()
    if not ok:
        raise NotSetUp(why)
    s = settings()
    client = Client(s.firecrawl_mcp_url.strip(), s.firecrawl_api_key, allow_private=True, timeout=TIMEOUT)
    client.start()
    if TOOL not in client.tool_names():
        raise NotSetUp("Firecrawl does not offer its search tool. Check the server version.")
    words = query.text if query.kind == "isbn" else f"{query.text} book"
    text = client.call_tool(TOOL, {"query": words, "limit": min(limit, 10)})
    return parse(text)[:limit]


def parse(text: str) -> list[Book]:
    """Keeps title, link and a short description of each result. Anything else in the answer is dropped."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise BadResponse() from e
    items = data.get("data") or data.get("results") or data.get("web") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise BadResponse()
    books = []
    for item in items[:10]:
        if not isinstance(item, dict):
            continue
        link = safe_link(str(item.get("url") or ""))
        title = clean(str(item.get("title") or ""), 300)
        if not link or not title:
            continue
        desc = clean(str(item.get("description") or ""), 700)
        books.append(Book(title=title, description=desc, link=link, kind="web", source=ID, source_name=NAME,
                          isbns=find(f"{title} {desc}")))
    return books
