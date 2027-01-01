"""The only way Bookhound reaches the internet. Every request passes these checks, in this order:

1. https only, and only a host from the list the source gives (no address comes from a user or from a web page).
2. The name is resolved, and every address must be public. A name that points at 127.0.0.1 or 10.x is refused.
3. Redirects are not followed by the client. Each one is checked again from step 1.
4. The answer has a time limit for the whole call, a size limit and a content type that must be on the list.

The address check and the connection each resolve the name, so a name could change in between. The guide says what
closes that gap: a firewall that lets the server reach only the listed hosts.
"""
import ipaddress
import json
import socket
import time
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit

import httpx

from .. import record
from ..config import settings
from .errors import BadResponse, Blocked, RateLimited, TooLarge, Timeout, Unavailable

MAX_REDIRECTS = 2
Resolver = Callable[[str, int, bool], None]


def user_agent() -> str:
    """The project name. A contact address is added only when the owner sets one."""
    contact = settings().online_contact.strip()
    return "Bookhound/1.0 (book search)" + (f" contact: {contact}" if contact else "")


def check_address(host: str, port: int, allow_private: bool) -> None:
    """Refuses a name when any address it resolves to is not public: loopback, private, link-local, shared or reserved."""
    if allow_private:
        return
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise Unavailable("The source's address could not be found. Check the internet connection.") from e
    for *_, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise Blocked()


def _check_url(p, hosts: set[str], allow_private: bool) -> None:
    """A host is listed by name, or by a suffix such as '.archive.org' for a family of servers that one owner runs."""
    if p.username or p.password:
        raise Blocked()
    local = allow_private and p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost", "::1")
    if p.scheme != "https" and not local:
        raise Blocked()
    host = (p.hostname or "").lower()
    if host not in hosts and not any(h.startswith(".") and host.endswith(h) for h in hosts):
        raise Blocked()


def call(method: str, url: str, *, hosts: set[str], accept: set[str], max_bytes: int, timeout: float,
         headers: dict | None = None, body: dict | None = None, allow_private: bool = False, follow: bool = True,
         transport: httpx.BaseTransport | None = None, resolve: Resolver = check_address, purpose: str = "book_metadata_api") -> tuple[int, dict, bytes]:
    """One request. Returns (status, response headers in lower case, body). Raises a typed OnlineError on any refusal.
    `purpose` is what the egress log calls the destination. A search server on this computer is noted too, because it passes the words on."""
    deadline = time.monotonic() + timeout
    current = url
    sent = {"user-agent": user_agent(), "accept": ", ".join(sorted(accept)), **(headers or {})}
    with httpx.Client(transport=transport, trust_env=False, follow_redirects=False) as client:
        for _hop in range(MAX_REDIRECTS + 1):
            p = urlsplit(current)
            _check_url(p, hosts, allow_private)
            resolve(p.hostname or "", p.port or (443 if p.scheme == "https" else 80), allow_private)
            left = deadline - time.monotonic()
            if left <= 0:
                raise Timeout()
            record.sent(purpose, p.hostname or "", f"{method} {current}" + (f"\n{json.dumps(body, ensure_ascii=False)}" if body else ""), "ONLINE_SEARCH is on, and a reader searched online")
            try:
                with client.stream(method, current, headers=sent, json=body, timeout=left) as r:
                    if follow and r.is_redirect:
                        current = urljoin(current, r.headers.get("location", ""))
                        continue
                    if r.status_code == 429:
                        raise RateLimited(retry_after=_seconds(r.headers.get("retry-after")))
                    if r.status_code >= 400:
                        raise Unavailable(f"The source answered with an error ({r.status_code}). Try again later.")
                    ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                    if int(r.headers.get("content-length") or 0) > max_bytes:
                        raise TooLarge()
                    data = bytearray()
                    for chunk in r.iter_bytes():
                        data.extend(chunk)
                        if len(data) > max_bytes:
                            raise TooLarge()
                        if time.monotonic() > deadline:
                            raise Timeout()
                    if data and accept and ctype not in accept:
                        raise BadResponse()
                    return r.status_code, {k.lower(): v for k, v in r.headers.items()}, bytes(data)
            except httpx.TimeoutException as e:
                raise Timeout() from e
            except httpx.HTTPError as e:
                raise Unavailable() from e
        raise Blocked("Too many redirects.")


def _seconds(value: str | None) -> float:
    try:
        return float(value or 60)
    except ValueError:
        return 60


def get_json(url: str, *, hosts: set[str], timeout: float, max_bytes: int = 2_000_000, transport=None, resolve: Resolver = check_address):
    """A JSON answer from an allowed host. Anything else is a bad response."""
    _, _, data = call("GET", url, hosts=hosts, accept={"application/json", "text/json"}, max_bytes=max_bytes, timeout=timeout,
                      transport=transport, resolve=resolve)
    try:
        return json.loads(data)
    except ValueError as e:
        raise BadResponse() from e
