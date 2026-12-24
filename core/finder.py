"""One search and one profile, as the local page shows them.

Claude suggests people from the open web and the registries add researchers. Nothing Claude says is
shown as confirmed until the cited page has been read here and carries both the name and the quote.
Nothing is stored: results live as long as the page that asked for them.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from core.ask import (
    ClaudeError,
    check_evidence,
    names_person,
    parse_description,
    scrub,
    web_content,
    web_people,
)
from core.content import ContentRequest, fetch_content
from core.engine import run_sources
from core.links import Page, collect_links, fetch_page, profile_link
from core.models import Hit, SourceName, SourceQuery
from core.people import Criteria, Person, find_people, web_queries
from core.resolve import canonical_url, fold, name_in_text, names_match, personal_domain
from core.sources import SOURCES

log = logging.getLogger("people_finder.finder")

MAX_PEOPLE = 15
MAX_REGISTRY_RECORDS = 60
PAGE_WORKERS = 8
POINTS = {
    ("met", True): 1.0, ("met", False): 0.5, ("partial", True): 0.4, ("partial", False): 0.2,
    ("mismatch", True): -0.3, ("mismatch", False): -0.15,
}  # fmt: skip
CONFIRMED = frozenset({"checked", "record"})
# GDELT is left out: its one-request-per-five-seconds limit makes a page wait over a minute.
NAME_SOURCES = (
    SourceName.ITUNES,
    SourceName.PODCAST_INDEX,
    SourceName.YOUTUBE,
    SourceName.TINYFISH_NEWS,
)
KINDS = {"episode": "podcast", "article": "news", "publication": "paper", "repo": "code",
         "release": "code"}  # fmt: skip

Progress = Callable[[str], None]


def _pages(urls: Iterable[str]) -> dict[str, Page | None]:
    unique = list(dict.fromkeys(u for u in urls if u.startswith(("https://", "http://"))))
    with ThreadPoolExecutor(max_workers=PAGE_WORKERS) as pool:
        return dict(zip(unique, pool.map(fetch_page, unique), strict=True))


def _unknown(label: str) -> dict[str, Any]:
    return {"label": label, "status": "unknown", "evidence": "", "source_url": None, "check": None}


def _score(traits: list[dict[str, Any]]) -> float:
    points = sum(POINTS.get((t["status"], t["check"] in CONFIRMED), 0.0) for t in traits)
    return round(points / max(1, len(traits)), 3)


def _person(name: str, traits: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    met = [t for t in traits if t["status"] == "met"]
    return {
        "name": name,
        "headline": "",
        "note": "",
        "location": "",
        "website": "",
        "profiles": [],
        "listed": {},
        "identifiers": {},
        "traits": traits,
        "confirmed": sum(t["check"] in CONFIRMED for t in met),
        "to_check": sum(t["check"] not in CONFIRMED for t in met),
        "of": len(traits),
        "score": _score(traits),
    } | over


def _from_web(
    raw: dict[str, Any], labels: Sequence[str], pages: dict[str, Page | None]
) -> dict[str, Any] | None:
    """A candidate with each claim checked, or None when no cited page supports them at all."""
    name = scrub(raw["name"])
    traits = [_unknown(label) for label in labels]
    for t in raw["traits"]:
        url, at = t["source_url"], t["trait"] - 1
        if t["status"] == "unknown" or url not in pages or not 0 <= at < len(labels):
            continue
        check = check_evidence(name, t["quote"], pages[url], raw["aliases"])
        if check != "absent":
            traits[at] = {
                "label": labels[at],
                "status": t["status"],
                "evidence": scrub(t["quote"]),
                "source_url": url,
                "check": check,
            }
    if not name or all(t["status"] == "unknown" for t in traits):
        return None
    # A GitHub profile that carries both the name and the quote is theirs, and so is what it lists.
    proven = {str(t["source_url"]) for t in traits if t["check"] == "checked"}
    github = {u: u for u in proven if (x := profile_link(u)) and x.platform == "github"}
    return _person(
        name,
        traits,
        headline=scrub(raw["headline"]),
        note=scrub(raw["note"]),
        listed=github,
        location=scrub(raw["location"]),
        website=raw["website"] if personal_domain(raw["website"]) else "",
        profiles=[u for u in raw["profiles"] if profile_link(u)],
    )


def _from_registry(p: Person) -> dict[str, Any]:
    traits = [
        {
            "label": m.criterion.capitalize(),
            "status": m.status,
            "evidence": m.evidence,
            "source_url": m.source_url,
            "check": None if m.status == "unknown" else "record",
        }
        for m in p.matches
    ]
    handles = p.entity.handles
    listed = {str(u): h.url for h in p.entity.hits for u in h.payload.get("links") or []}
    website = next((u for u in listed if personal_domain(u) and not profile_link(u)), "")
    return _person(
        p.entity.display_name,
        traits,
        headline=next((h.snippet for h in p.entity.hits if h.snippet), ""),
        website=website,
        listed=listed,
        identifiers={k: handles[k] for k in ("orcid", "openalex", "github") if k in handles},
    )


def _marks(p: dict[str, Any]) -> set[str]:
    """What identifies this person beyond a name."""
    links = [link for u in (*p["profiles"], *p["listed"]) if (link := profile_link(u))]
    marks = {f"{x.platform}:{x.handle.lower()}" for x in links}
    if domain := personal_domain(p["website"]):
        marks.add(domain)
    return marks


def _combine(web: list[dict[str, Any]], registry: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Join a web and a registry entry only when the name and a personal link both agree."""
    out = list(web)
    for r in registry:
        same = next(
            (w for w in web if names_match(w["name"], r["name"]) and _marks(w) & _marks(r)), None
        )
        if same is None:
            out.append(r)
        else:
            same["identifiers"] |= r["identifiers"]
            same["listed"] |= r["listed"]
            same["registry_traits"] = r["traits"]
    return out


def _criteria(parsed: dict[str, Any]) -> Criteria | None:
    try:
        return Criteria(
            schools=tuple(parsed["schools"]),
            degree=parsed["degree"] or None,
            fields=tuple(parsed["fields"]),
            employers=tuple(parsed["employers"]),
            locations=tuple(parsed["locations"]),
            backgrounds=tuple(parsed["backgrounds"]),
            keywords=tuple(parsed["keywords"]),
        )
    except ValueError:
        return None


def _links(p: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        found = collect_links(p["name"], p["website"], p["profiles"], listed=p["listed"])
    except Exception as exc:  # one odd page must not lose the whole result
        log.warning("links failed: %s", type(exc).__name__)
        found = []
    return [dataclasses.asdict(x) for x in found]


def search(
    description: str,
    *,
    exclude: Sequence[str] = (),
    like: str | None = None,
    progress: Progress = lambda _: None,
) -> dict[str, Any]:
    progress("Reading your description")
    parsed = parse_description(description)
    labels = [scrub(t) for t in parsed["traits"]] or [description]
    result: dict[str, Any] = {
        "description": description, "traits": labels, "people": [], "not_confirmed": 0,
        "notes": [], "web_searches": [],
        "declined": parsed["decline_reason"] if parsed["decline"] else "",
    }  # fmt: skip
    if parsed["decline"]:
        return result
    criteria = _criteria(parsed)
    result["web_searches"] = web_queries(criteria)[:1] if criteria else []

    def from_web() -> tuple[list[dict[str, Any]], int]:
        found = web_people(description, labels, exclude=exclude, like=like)
        progress(f"Checking the pages behind {len(found)} people")
        pages = _pages(t["source_url"] for raw in found for t in raw["traits"])
        kept = [p for raw in found if (p := _from_web(raw, labels, pages))]
        return kept, len(found) - len(kept)

    def from_registry() -> list[dict[str, Any]]:
        # The registries hold researchers, so other searches would only add noise.
        if criteria is None or not (criteria.schools or criteria.degree or criteria.employers):
            return []
        found = find_people(criteria, limit=MAX_PEOPLE, max_records=MAX_REGISTRY_RECORDS)
        return [_from_registry(p) for p in found.people]

    progress("Searching the web, usually one to three minutes")
    with ThreadPoolExecutor(max_workers=2) as pool:
        web_job, registry_job = pool.submit(from_web), pool.submit(from_registry)
        web: list[dict[str, Any]] = []
        try:
            web, result["not_confirmed"] = web_job.result()
        except ClaudeError as exc:
            result["notes"].append(str(exc))
        registry = registry_job.result()

    skip = {fold(n) for n in exclude}
    people = [p for p in _combine(web, registry) if fold(p["name"]) not in skip]
    people.sort(key=lambda p: (-p["score"], p["name"]))
    people = people[:MAX_PEOPLE]
    progress(f"Collecting the accounts {len(people)} people list")
    with ThreadPoolExecutor(max_workers=PAGE_WORKERS) as pool:
        for p, links in zip(people, pool.map(_links, people), strict=True):
            p["links"] = links
    result["people"] = people
    return result


def _hit_item(h: Hit, check: str) -> dict[str, Any]:
    p = h.payload
    where = p.get("show") or p.get("venue") or p.get("publisher") or p.get("domain") or ""
    return {
        "kind": KINDS.get(h.kind, h.kind),
        "title": f"{h.title} ({where})" if where else h.title,
        "url": h.url,
        "date": str(p.get("published") or "")[:10],
        "check": check,
    }


def _identified(person: dict[str, Any]) -> list[dict[str, Any]]:
    """Papers and code fetched by the person's own identifiers, never by name."""
    ids = person.get("identifiers") or {}
    own = (x for x in person.get("links") or [] if x["basis"] == "own")
    github = ids.get("github") or next(
        (x["handle"] for x in own if x["platform"] == "github"), None
    )
    openalex = ids.get("openalex")
    if not openalex and ids.get("orcid"):
        author = SOURCES[SourceName.OPENALEX].fetch(f"orcid:{ids['orcid']}")
        openalex = author.payload.get("openalex_id") if author else None
    request = ContentRequest(openalex=openalex, github=github)
    return [_hit_item(h, "record") for o in fetch_content(request) for h in o.hits]


def _by_name(name: str) -> list[dict[str, Any]]:
    outcomes = run_sources(NAME_SOURCES, SourceQuery(person=name, description=None, limit=10))
    hits = [h for o in outcomes for h in o.hits if h.kind != "profile"]
    return [_hit_item(h, "open") for h in hits if name_in_text(name, f"{h.title} {h.snippet}")]


def profile(person: dict[str, Any], progress: Progress = lambda _: None) -> dict[str, Any]:
    """What one person published, plus any further accounts, newest first."""
    name, website = str(person["name"]), str(person.get("website") or "")
    notes: list[str] = []

    def from_web() -> tuple[list[dict[str, Any]], str, list[str]]:
        found = web_content(name, str(person.get("headline") or ""), website)
        pages = _pages(i["url"] for i in found["items"])
        items = [
            i | {"title": scrub(i["title"]), "check": check}
            for i in found["items"]
            if i["url"] in pages and (check := names_person(name, pages[i["url"]])) != "absent"
        ]
        return items, found["website"], found["profiles"]

    progress("Looking for talks, podcasts, videos, and articles")
    with ThreadPoolExecutor(max_workers=3) as pool:
        web_job = pool.submit(from_web)
        own_job, name_job = pool.submit(_identified, person), pool.submit(_by_name, name)
        items: list[dict[str, Any]] = []
        found_site, profiles = "", list(person.get("profiles") or [])
        try:
            items, found_site, more = web_job.result()
            profiles += more
        except ClaudeError as exc:
            notes.append(str(exc))
        items += own_job.result() + name_job.result()

    unique: dict[str, dict[str, Any]] = {}
    for item in items:
        unique.setdefault(canonical_url(item["url"]), item)
    progress("Collecting their accounts")
    website = website or (found_site if personal_domain(found_site) else "")
    listed = dict(person.get("listed") or {})
    links = _links({"name": name, "website": website, "profiles": profiles, "listed": listed})
    ordered = sorted(unique.values(), key=lambda i: str(i["date"]), reverse=True)
    return {"name": name, "website": website, "links": links, "items": ordered, "notes": notes}
