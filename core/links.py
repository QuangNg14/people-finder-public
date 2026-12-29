"""Social accounts a person publishes about themselves, read from pages they control.

Social networks themselves are never fetched: their terms forbid it, and guessing that the same
username is the same person is how wrong matches happen. An account is `own` when the person's own
page or profile lists it, `site` when their site links it but it may belong to a company, and
`search` when only a web search suggested it.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
import ssl
import time
import unicodedata
import zlib
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from typing import Any, Literal
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import httpcore
import httpx

from core.evidence import (
    LINK_PAGES,
    Page,
    handle_matches,
    is_own_site,
    names_agree,
    names_person,
)
from core.http import SourceError
from core.models import SourceName
from core.resolve import canonical_url, personal_domain
from core.sources import SOURCES
from core.sources.github import GitHub

log = logging.getLogger("people_finder.links")

Basis = Literal["own", "site", "search"]
BASIS_ORDER: dict[Basis, int] = {"own": 0, "site": 1, "search": 2}

USER_AGENT = "Mozilla/5.0 (compatible; people-finder/0.1)"
MAX_BYTES = 2_000_000
MAX_TITLE = 300
MAX_REDIRECTS = 5
MAX_GITHUB = 3
PAGE_TIMEOUT = 10.0
PAGE_DEADLINE = 20.0  # the timeout above is per read, so a trickle would never end

NO_FETCH = (
    "linkedin.com", "facebook.com", "fb.com", "instagram.com", "threads.net", "threads.com",
    "x.com", "twitter.com", "tiktok.com",
)  # fmt: skip

_SLUG = r"([\w.%-]+)"
_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple(
    (host, platform, re.compile(pattern))
    for host, platform, pattern in (
        ("linkedin.com", "linkedin", rf"/in/{_SLUG}"),
        ("facebook.com", "facebook", rf"/{_SLUG}"),
        ("instagram.com", "instagram", rf"/{_SLUG}"),
        ("threads.net", "threads", rf"/@{_SLUG}"),
        ("threads.com", "threads", rf"/@{_SLUG}"),
        ("twitter.com", "x", rf"/{_SLUG}"),
        ("x.com", "x", rf"/{_SLUG}"),
        ("youtube.com", "youtube", rf"/(?:@|channel/|c/|user/)?{_SLUG}"),
        ("tiktok.com", "tiktok", rf"/@{_SLUG}"),
        ("bsky.app", "bluesky", rf"/profile/{_SLUG}"),
        ("github.com", "github", rf"/{_SLUG}"),
        ("podcasts.apple.com", "podcast", r"/(?:[a-z]{2}/)?podcast/(?:[^/]+/)?(id\d+)"),
        ("open.spotify.com", "podcast", r"/show/(\w+)"),
    )
)
_NOT_ACCOUNTS = frozenset(
    {
        "about", "account", "accounts", "ads", "business", "c", "channel", "creators", "dialog",
        "embed", "events", "explore", "features", "feed", "gaming", "groups", "hashtag", "help",
        "home", "i", "iframe_api", "intent", "legal", "live", "login", "marketplace", "messages",
        "oembed", "orgs", "p", "pages", "people", "photo", "playlist", "plugins", "podcasts",
        "policies", "premium", "pricing", "privacy", "redirect", "reel", "reels", "results",
        "search", "settings", "share", "sharer", "shorts", "signup", "sponsors",
        "stories", "terms", "topics", "tr", "trending", "tv", "user", "watch",
    }
)  # fmt: skip


# A bare youtube.com/name is a channel, except for the site's own pages.
_YOUTUBE_PAGES = frozenset(
    {
        "attribution_link", "clip", "dashboard", "feeds", "get_video_info", "handle",
        "howyoutubeworks", "jobs", "kids",
        "library", "logout", "movies", "music", "my_videos", "new", "news", "paid_memberships",
        "player_api", "post", "press", "signin", "source", "sports", "subscription_center",
        "subscription_manager", "t", "upload", "verify", "yt",
    }
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Link:
    platform: str
    url: str
    handle: str
    basis: Basis = "search"
    found_on: str | None = None


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".").removeprefix("www.")
    except ValueError:  # malformed, such as "https://[bad"
        return ""


def _join(base: str, href: str) -> str:
    try:
        return urljoin(base, href.strip())
    except ValueError:
        return ""


def on_host(url: str, hosts: Iterable[str]) -> bool:
    host = _host(url)
    return any(host == h or host.endswith("." + h) for h in hosts)


# Some old Facebook addresses are a phone number: Vietnamese, or American with its country code.
_PHONE = re.compile(r"\+?(?:(?:0|84)\d{8,10}|1[2-9]\d{9})")


def profile_link(url: str) -> Link | None:
    """The account a URL points to, or None for posts, share buttons, and everything else."""
    url = url.strip()
    if not url.startswith(("https://", "http://")) or not _host(url):
        return None
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    if on_host(url, ("facebook.com",)) and path == "/profile.php":
        ids = parse_qs(parts.query).get("id")
        if not ids or not (ids[0].isascii() and ids[0].isdigit()) or _PHONE.fullmatch(ids[0]):
            return None
        return Link("facebook", f"https://www.facebook.com/profile.php?id={ids[0]}", ids[0])
    for host, platform, pattern in _PATTERNS:
        if not on_host(url, (host,)):
            continue
        found = pattern.fullmatch(path)
        if found is None or found[1].lower() in _NOT_ACCOUNTS:
            return None
        # A Facebook post ("permalink.php?...") or one episode of a show, not the account.
        if found[1].lower().endswith(".php") or _episode(url) or _PHONE.fullmatch(found[1]):
            return None
        if platform == "youtube" and path == f"/{found[1]}":
            own_page = found[1].lower() in _YOUTUBE_PAGES
            if own_page or _host(url) not in ("youtube.com", "m.youtube.com"):
                return None
        handle = unicodedata.normalize("NFC", unquote(found[1]))
        # Country hosts and tracking parameters are dropped so one account is one link.
        site = host if platform in ("podcast", "bluesky", "github", "x") else f"www.{host}"
        return Link(platform, f"https://{site}{path}", handle)
    return None


def _episode(url: str) -> str | None:
    if not on_host(url, ("podcasts.apple.com",)):
        return None
    return next(iter(parse_qs(urlsplit(url).query).get("i", [])), None)


def page_key(url: str) -> str:
    """One spelling per page or account, so www, country hosts, and slashes do not matter.

    Empty for an address that cannot be read.
    """
    link = profile_link(url)
    if link:
        return f"{link.platform}:{link.handle.lower()}"
    if episode := _episode(url):
        return f"episode:{episode}"
    try:
        return canonical_url(url).split("://", 1)[-1]
    except ValueError:
        return ""


# Tags that style words inside a sentence. Any other tag starts a new line of text.
_INLINE = frozenset({"a", "b", "strong", "em", "i", "u", "mark", "sup", "sub", "abbr"})


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, bool]] = []
        self.text: list[str] = []
        self.titles: list[str] = []  # the first is the page's; icons have titles too
        self.headings: list[str] = []
        self.data: list[str] = []  # what scripts carry, not shown to a reader
        self._in_script = False
        self._skip = 0
        self._in_title = False
        self._in_heading = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        self._break(tag)
        if tag in ("a", "link") and a.get("href"):
            self.links.append((a["href"] or "", "me" in (a.get("rel") or "").lower().split()))
        self._skip += tag in ("script", "style", "noscript")
        self._in_script = tag == "script"
        if tag == "title":
            self._in_title = True
            self.titles.append("")
        if tag == "h1":
            self._in_heading = True
            self.headings.append("")

    def _break(self, tag: str) -> None:
        if tag not in _INLINE:
            self.text.append("\n")

    def handle_endtag(self, tag: str) -> None:
        self._break(tag)
        if tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
            self._in_script = False
        if tag == "title":
            self._in_title = False
        if tag == "h1":
            self._in_heading = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.titles[-1] += data
        elif not self._skip:
            self.text.append(re.sub(r"\s+", " ", data))
            if self._in_heading:
                self.headings[-1] += data
        elif self._in_script:
            self.data.append(data)


def _read(html: str) -> _Reader:
    reader = _Reader()
    reader.feed(html)
    return reader


def hrefs(html: str) -> list[str]:
    return [href for href, _ in _read(html).links]


# Hosts such as platform.twitter.com and api.github.com serve code, not accounts.
_DATA_URL = re.compile(
    r"https?://(?:(?:www|m|mobile|[a-z]{2})\.)?"
    rf"(?:{'|'.join(re.escape(host) for host, _, _ in _PATTERNS)})/[^\s\"'<>\\]+"
)


def _data_links(reader: _Reader) -> list[Link]:
    """Accounts a page keeps only in its script data, where slashes may be escaped."""
    data = "".join(reader.data)
    for slash in ("\\u002F", "\\u002f", "\\/"):
        data = data.replace(slash, "/")
    found = filter(None, map(profile_link, _DATA_URL.findall(data)))
    return [link for link in found if not link.handle.endswith(".js")]


def _public_addresses(host: str, port: int) -> list[str]:
    """Where a host is. Nothing if any answer is this machine or network, as hosts are untrusted."""
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return []
    addresses = [str(f[4][0]) for f in found]
    if not all(ipaddress.ip_address(a).is_global for a in addresses):
        return []
    return sorted(addresses, key=lambda a: ":" in a)  # not every network has IPv6


def _time_left(deadline: float, timeout: float | None) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise httpcore.ReadTimeout("the page took too long")
    return left if timeout is None else min(left, timeout)


class _Timed(httpcore.NetworkStream):
    """A connection that ends at the deadline. A timeout alone starts again with every byte."""

    def __init__(self, stream: httpcore.NetworkStream, deadline: float) -> None:
        self._stream, self._deadline = stream, deadline

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._stream.read(max_bytes, _time_left(self._deadline, timeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._stream.write(buffer, _time_left(self._deadline, timeout))

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        left = _time_left(self._deadline, timeout)
        return _Timed(self._stream.start_tls(ssl_context, server_hostname, left), self._deadline)

    def get_extra_info(self, info: str) -> Any:
        return self._stream.get_extra_info(info)


class _PublicOnly(httpcore.SyncBackend):
    """Connects to the very addresses that were checked, so a name cannot change its answer."""

    def __init__(self, deadline: float) -> None:
        self._deadline = deadline

    def connect_tcp(
        self, host: str, port: int, timeout: float | None = None, *args: Any, **kwargs: Any
    ) -> httpcore.NetworkStream:
        for address in _public_addresses(host, port):
            left = _time_left(self._deadline, timeout)
            try:
                stream = super().connect_tcp(address, port, left, *args, **kwargs)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                log.info("address not reached: %s", type(exc).__name__)
                continue
            return _Timed(stream, self._deadline)
        raise httpcore.ConnectError("no public address answered")


_PACKINGS = frozenset({"br", "compress", "deflate", "x-gzip", "zstd"})


def _body(resp: httpx.Response, deadline: float) -> bytes | None:
    """At most MAX_BYTES, unpacked here because a small packed page can unfold into gigabytes."""
    packing = resp.headers.get("Content-Encoding", "").strip().lower()
    if "," in packing or packing in _PACKINGS:
        return None  # only gzip was asked for; any other word, such as "utf-8", is a plain page
    unpack = zlib.decompressobj(zlib.MAX_WBITS | 16) if packing == "gzip" else None
    body = b""
    for raw in resp.iter_raw():
        body += unpack.decompress(raw, MAX_BYTES - len(body) + 1) if unpack else raw
        if time.monotonic() > deadline:
            log.info("page not read: too slow")
            return None
        if len(body) > MAX_BYTES or (unpack and unpack.eof):
            break
    return body[:MAX_BYTES]


def read_page(url: str, html: str) -> Page:
    reader = _read(html)
    title, heading = ("".join(x[:1])[:MAX_TITLE] for x in (reader.titles, reader.headings))
    lines = (" ".join(t.split()) for t in "".join(reader.text).split("\n"))
    text = "\n".join(filter(None, lines))
    return Page(url, " ".join(title.split()), text, html, " ".join(heading.split()))


def fetch_page(url: str) -> Page | None:
    """One public HTML page, or None when it is refused, unreadable, or not a web page."""
    current = url if "://" in url else f"https://{url}"
    deadline = time.monotonic() + PAGE_DEADLINE
    transport = httpx.HTTPTransport()
    transport._pool._network_backend = _PublicOnly(deadline)  # httpx has no public option for it
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    try:
        with httpx.Client(transport=transport, timeout=PAGE_TIMEOUT, headers=headers) as client:
            for _ in range(MAX_REDIRECTS):
                if time.monotonic() > deadline:
                    return None
                target = httpx.URL(current)
                # As text, the target spells its host the way it is connected to.
                if target.scheme not in ("http", "https") or on_host(str(target), NO_FETCH):
                    return None
                if not _public_addresses(target.raw_host.decode("ascii"), target.port or 443):
                    return None
                with client.stream("GET", current) as resp:
                    if resp.is_redirect:
                        current = urljoin(current, resp.headers.get("Location", ""))
                        continue
                    kind = resp.headers.get("Content-Type", "")
                    if resp.status_code != 200 or "html" not in kind:
                        return None
                    body = _body(resp, deadline)
                    if body is None:
                        return None
                    html = body.decode(resp.encoding or "utf-8", errors="replace")
                    return read_page(current, html)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, LookupError, zlib.error) as exc:
        log.info("page not read: %s", type(exc).__name__)
    return None


def _is_theirs(handle: str, name: str, known: Iterable[str]) -> bool:
    return handle_matches(handle, name) or handle.lower() in {k.lower() for k in known}


def own_links(
    html: str, page_url: str, name: str, known: Iterable[str] = (), *, scripts: bool = True
) -> list[Link]:
    """Accounts linked from a page the person controls, without claiming a friend's account.

    One that is only in script data may be a commenter's or a tool's, so it is never "own".
    """
    known = tuple(known)
    seen: dict[tuple[str, str], tuple[Link, bool]] = {}
    reader = _read(html)
    for href, me in reader.links:
        url = _join(page_url, href)
        link = profile_link(url)
        if link is None:
            continue
        key = (link.platform, link.handle.lower())
        seen[key] = (link, me or (key in seen and seen[key][1]))
    shown = set(seen)
    visible = {platform for platform, _ in shown}
    for link in _data_links(reader) if scripts else []:
        if link.platform not in visible:
            seen.setdefault((link.platform, link.handle.lower()), (link, False))
    on_platform = Counter(link.platform for link, _ in seen.values())
    out: list[Link] = []
    for key, (link, me) in seen.items():
        theirs = me or _is_theirs(link.handle, name, known)
        if theirs and key in shown:
            out.append(replace(link, basis="own", found_on=page_url))
        elif theirs or on_platform[link.platform] == 1:
            out.append(replace(link, basis="site", found_on=page_url))
    return out


def page_accounts(name: str, page: Page) -> list[Link]:
    """Accounts on someone else's page about this person, such as a speaker or mentor profile.

    The site links its own accounts there too, so only a handle made of their name counts, or the
    page's one personal LinkedIn profile.
    """
    return [
        replace(x, basis="site")
        for x in own_links(page.html, page.url, name)
        if x.platform == "linkedin" or handle_matches(x.handle, name)
    ]


def _site_links(name: str, website: str, known: Iterable[str]) -> list[Link]:
    known = tuple(known)
    page = fetch_page(website)
    if page is None:
        return []
    if not is_own_site(name, page):
        if names_person(name, page) != "checked":
            return []
        # A company, podcast, or event page: its accounts are its own, so keep only their name's.
        return [
            replace(x, basis="site")
            for x in own_links(page.html, website, name, known)
            if _is_theirs(x.handle, name, known)
        ]
    found = own_links(page.html, website, name, known)
    hubs = {
        h
        for href, _ in _read(page.html).links
        if on_host(h := _join(website, href), LINK_PAGES)
        if urlsplit(h).path.strip("/")  # not the service itself, as in "Made with Linktree"
    }
    named = sorted(h for h in hubs if _is_theirs(urlsplit(h).path.strip("/"), name, known))
    hub = named[0] if named else next(iter(hubs)) if len(hubs) == 1 else None
    linked = fetch_page(hub) if hub else None
    if hub and linked:
        # A link page under their name lists only their accounts; another may be a colleague's.
        basis: Basis = "own" if named or is_own_site(name, linked) else "site"
        shown = own_links(linked.html, hub, name, known, scripts=False)
        found += [replace(x, basis=basis) for x in shown]
    return found


def _github_accounts(login: str) -> tuple[dict[str, Any], list[str]]:
    source = SOURCES[SourceName.GITHUB]
    hit = source.fetch(login)
    if hit is None or not isinstance(source, GitHub):
        return {}, []
    try:
        return hit.payload, source.social_accounts(login)
    except SourceError:
        return hit.payload, []


def collect_links(
    name: str,
    website: str | None,
    profiles: Iterable[str],
    listed: Mapping[str, str] | None = None,
    linked: Mapping[str, str] | None = None,
    spellings: Iterable[str] = (),
) -> list[Link]:
    """Every account found for one person, each with how it was found, strongest first.

    `profiles` came from a search. `listed` maps links the person entered in their own public
    record to that record, and `linked` maps links on a page about them to that page.
    """
    found = [link for url in profiles if (link := profile_link(url))]
    found += [
        replace(link, basis="own", found_on=record)
        for url, record in (listed or {}).items()
        if (link := profile_link(url))
    ]
    searched = {x.handle.lower() for x in found if x.platform == "linkedin"}
    found += [
        replace(link, basis="site", found_on=page)
        for url, page in (linked or {}).items()
        if (link := profile_link(url))
    ]
    known = [x.handle for x in found if x.basis == "own"]
    namesake = False
    if website and not on_host(website, NO_FETCH):
        on_site = _site_links(name, website, known)
        shown = {x.handle.lower() for x in on_site if x.platform == "linkedin"}
        # The search gave another LinkedIn, so this may be the site of someone with their name.
        namesake = bool(searched and shown) and not searched & shown
        found += [replace(x, basis="site") for x in on_site] if namesake else on_site
    tried: set[str] = set()
    for github in sorted((x for x in found if x.platform == "github"), key=_strength):
        if github.handle.lower() in tried or len(tried) == MAX_GITHUB:
            continue
        tried.add(github.handle.lower())
        payload, accounts = _github_accounts(github.handle)
        on_github = str(payload.get("name") or "")
        if names_agree(name, on_github):
            domain = personal_domain(website)
            agrees = domain is not None and domain == personal_domain(payload.get("blog"))
            agrees = agrees and not namesake
            basis: Basis = "own" if github.basis == "own" or agrees else "search"
            found.append(replace(github, basis=basis, found_on=github.found_on or website))
            x_handle = payload.get("twitter_username")
            urls = [*accounts, *([f"https://x.com/{x_handle}"] if x_handle else [])]
            found += [
                replace(link, basis=basis, found_on=github.url)
                for url in urls
                if (link := profile_link(url))
            ]
            break
        if on_github and github.found_on == github.url:
            # A company page can carry the founder's name and still not be the founder's account.
            found.remove(github)
    best = strongest(found)
    pages, names = set((linked or {}).values()), (name, *spellings)
    hosts = [
        x
        for x in best
        if x.platform == "linkedin" and x.basis == "site" and x.found_on in pages
        if x.handle.lower() not in searched
        if not any(handle_matches(x.handle, n) for n in names)
    ]
    # A page about them may link its host's LinkedIn, so any other one comes before it.
    others = any(x.platform == "linkedin" and x not in hosts for x in best)
    return [x for x in best if not (others and x in hosts)]


def strongest(found: Iterable[Link]) -> list[Link]:
    """Each account once, by its best evidence."""
    best: dict[tuple[str, str], Link] = {}
    for link in sorted(found, key=_strength):
        best.setdefault((link.platform, link.handle.lower()), link)
    # Once they list an account themselves, a different one from a search is probably not theirs.
    listed_on = {x.platform for x in best.values() if x.basis == "own"}
    return [x for x in best.values() if x.basis != "search" or x.platform not in listed_on]


def _strength(link: Link) -> int:
    return BASIS_ORDER[link.basis]
