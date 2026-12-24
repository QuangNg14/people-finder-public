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

from core.ask import ClaudeError, parse_description, web_content, web_people
from core.content import ContentRequest, fetch_content
from core.engine import run_sources
from core.evidence import HOSTED_SITES, Page, check_evidence, is_about, same_person, scrub
from core.links import (
    collect_links,
    fetch_page,
    on_host,
    page_accounts,
    page_key,
    profile_link,
)
from core.models import Hit, SourceName, SourceQuery
from core.people import Criteria, PeopleResult, Person, find_people, web_queries
from core.resolve import fold, name_in_text, names_match, personal_domain
from core.sources import SOURCES

log = logging.getLogger("people_finder.finder")

MAX_PEOPLE = 15
MAX_REGISTRY_RECORDS = 60
PAGE_WORKERS = 8
# One web search finds different people each time, so two run at once and their lists are joined.
ANGLES = (
    "events and communities: speaker pages, meetups, podcasts, interviews, groups, and news",
    "work and personal pages: company teams, personal sites, blogs, directories, and "
    "site:linkedin.com/in by role, employer, and city",
)
POINTS = {"met": 1.0, "partial": 0.4, "mismatch": -0.3}
TRUST = {"checked": 1.0, "record": 1.0, "page": 0.75, "open": 0.5}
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

# Links here are a phone number or an inbox, whatever they are listed as.
CONTACT_HOSTS = (
    "zalo.me", "wa.me", "wa.link", "whatsapp.com", "t.me", "telegram.me", "m.me", "messenger.com",
    "viber.com", "signal.me", "line.me",
)  # fmt: skip
SOURCE_NAMES = {
    SourceName.ORCID: "ORCID", SourceName.OPENALEX: "OpenAlex", SourceName.GITHUB: "GitHub",
    SourceName.EXA: "Exa", SourceName.ITUNES: "Apple Podcasts",
    SourceName.PODCAST_INDEX: "Podcast Index", SourceName.YOUTUBE: "YouTube",
    SourceName.TINYFISH_NEWS: "TinyFish news",
}  # fmt: skip

Progress = Callable[[str], None]


def _is_web(url: str) -> bool:
    return url.startswith(("https://", "http://")) and not on_host(url, CONTACT_HOSTS)


def _website(url: str) -> str:
    """A personal site as a plain web link, or nothing."""
    if not _is_web(url) or profile_link(url):
        return ""
    if on_host(url, HOSTED_SITES):
        # On these services the site is a person's only below the front page.
        return "" if page_key(url) in HOSTED_SITES else url
    return url if personal_domain(url) else ""


def _name_key(name: str) -> str:
    return fold(name) or name.casefold().strip()  # some scripts have no plain spelling


def _coverage(failed: Iterable[str], unkeyed: Iterable[str]) -> list[str]:
    """What was not searched, so a short result never looks like a complete one (D18)."""
    notes = []
    if names := sorted(set(failed)):
        notes.append(f"No answer from {', '.join(names)}, so some results may be missing.")
    if names := sorted(set(unkeyed)):
        notes.append(f"Not searched, no key set: {', '.join(names)}.")
    return notes


def _registry_notes(found: PeopleResult) -> list[str]:
    silent = [x for x in found.steps if x.found is None and not x.read and x.note]
    unkeyed = [x for x in silent if x.note.startswith("missing_key")]
    failed = [x for x in silent if not x.note.startswith(("missing_key", "empty", "skipped"))]
    failed += [x for x in found.steps if " failed (" in x.note]
    return _coverage(
        (SOURCE_NAMES.get(x.source, x.source) for x in failed),
        (SOURCE_NAMES.get(x.source, x.source) for x in unkeyed),
    )


def _pages(urls: Iterable[str]) -> dict[str, Page | None]:
    unique = list(dict.fromkeys(filter(_is_web, urls)))
    with ThreadPoolExecutor(max_workers=PAGE_WORKERS) as pool:
        return dict(zip(unique, pool.map(fetch_page, unique), strict=True))


def _unknown(label: str) -> dict[str, Any]:
    return {"label": label, "status": "unknown", "evidence": "", "source_url": None, "check": None}


def _score(traits: list[dict[str, Any]]) -> float:
    points = sum(POINTS.get(t["status"], 0.0) * TRUST.get(t["check"], 0.0) for t in traits)
    return round(points / max(1, len(traits)), 3)


def _person(name: str, traits: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    met = [t for t in traits if t["status"] == "met"]
    return {
        "name": name,
        "aliases": [],
        "headline": "",
        "organization": "",
        "note": "",
        "location": "",
        "website": "",
        "profiles": [],
        "listed": {},
        "linked": {},
        "identifiers": {},
        "traits": traits,
        "confirmed": sum(t["check"] in CONFIRMED for t in met),
        "to_check": sum(t["check"] not in CONFIRMED for t in met),
        "of": len(traits),
        "score": _score(traits),
    } | over


def _keys(urls: Iterable[str]) -> set[str]:
    return {key for u in urls if u and (key := page_key(u))}


def _same_candidate(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """One person in both lists: the name agrees, and so does a site, an account, or a page."""
    if not names_match(a["name"], b["name"]):
        return False
    sites, cited = [], []
    for raw in (a, b):
        linkedin = {k for k in _keys(raw["profiles"]) if k.startswith("linkedin:")}
        sites.append((_keys([raw["website"]]), linkedin))
        cited.append(_keys([raw["website"], *raw["profiles"], *_cited(raw)]))
    differ = any(x and y and not x & y for x, y in zip(*sites, strict=True))
    return not differ and bool(cited[0] & cited[1])


def _cited(raw: dict[str, Any]) -> list[str]:
    return [t["source_url"] for t in raw["traits"]]


def _join(lists: Iterable[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One entry per person. People one search kept apart stay apart."""
    out: list[dict[str, Any]] = []
    for found in lists:
        earlier = list(out)
        for raw in found:
            same = next((o for o in earlier if _same_candidate(o, raw)), None)
            if same is None:
                out.append(dict(raw))
                continue
            earlier.remove(same)
            for key in ("aliases", "profiles", "traits"):
                same[key] = [*same[key], *raw[key]]
            for key in ("headline", "organization", "location", "website"):
                same[key] = same[key] or raw[key]
            if raw["note"] not in same["note"]:
                same["note"] = f"{same['note']} {raw['note']}".strip()
    return out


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
        claim = {
            "label": labels[at],
            "status": t["status"],
            "evidence": scrub(t["quote"]),
            "source_url": url,
            "check": check,
        }
        # A trait can come back twice, and the better supported answer stays.
        if TRUST.get(check, 0.0) > TRUST.get(traits[at]["check"], 0.0):
            traits[at] = claim
    if not name or all(t["status"] == "unknown" for t in traits):
        return None
    # A GitHub profile under their name that carries the quote is theirs, and so is what it lists.
    proven = {str(t["source_url"]) for t in traits if t["check"] in ("checked", "page")}
    github = {
        u: u
        for u in proven
        if (x := profile_link(u)) and x.platform == "github"
        if (page := pages[u]) and is_about(name, page)
    }
    # A speaker or mentor profile about them often links the accounts their own site would.
    linked = {
        x.url: u
        for u in sorted(proven - set(github))
        if (page := pages[u]) and is_about(name, page)
        for x in page_accounts(name, page)
    }
    return _person(
        name,
        traits,
        aliases=list(dict.fromkeys(scrub(a) for a in raw["aliases"])),
        headline=scrub(raw["headline"]),
        organization=scrub(raw["organization"]),
        note=scrub(raw["note"]),
        listed=github,
        linked=linked,
        location=scrub(raw["location"]),
        website=_website(raw["website"]),
        profiles=[u for u in raw["profiles"] if profile_link(u)],
    )


def _from_registry(p: Person) -> dict[str, Any]:
    traits = [
        {
            "label": m.criterion.capitalize(),
            "status": m.status,
            "evidence": scrub(m.evidence),
            "source_url": m.source_url,
            "check": None if m.status == "unknown" else "record",
        }
        for m in p.matches
    ]
    handles = p.entity.handles
    listed = {
        str(u): h.url
        for h in p.entity.hits
        for u in h.payload.get("links") or []
        if _is_web(str(u))
    }
    website = next((u for u in listed if _website(u) and not profile_link(u)), "")
    return _person(
        p.entity.display_name,
        traits,
        headline=scrub(next((h.snippet for h in p.entity.hits if h.snippet), "")),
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


def _labels(parsed: dict[str, Any]) -> list[str]:
    """The traits to check. The model sometimes lists a requirement but leaves it out of these."""
    labels = [scrub(t) for t in parsed["traits"]]
    for wanted in ("schools", "employers", "locations", "backgrounds"):
        said = f" {fold(' '.join(labels))} "
        if parsed[wanted] and not any(f" {fold(v)} " in said for v in parsed[wanted]):
            labels.append(scrub(parsed[wanted][0]))
    return labels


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
        found = collect_links(
            p["name"], p["website"], p["profiles"], listed=p["listed"], linked=p["linked"]
        )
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
    labels = _labels(parsed) or [description]
    result: dict[str, Any] = {
        "description": description, "traits": labels, "people": [], "not_confirmed": 0,
        "notes": [], "web_searches": [],
        "declined": "",
    }  # fmt: skip
    if parsed["decline"]:
        reason = scrub(parsed["decline_reason"]).strip('"')
        result["declined"] = reason or "This looks like a search for one private person or a minor."
        return result
    criteria = _criteria(parsed)
    result["web_searches"] = web_queries(criteria)[:1] if criteria else []

    def from_web() -> tuple[list[dict[str, Any]], int]:
        with ThreadPoolExecutor(max_workers=len(ANGLES)) as pool:
            jobs = [
                pool.submit(web_people, description, labels, angle=a, exclude=exclude, like=like)
                for a in ANGLES
            ]
        errors = [str(e) for job in jobs if isinstance(e := job.exception(), ClaudeError)]
        if len(errors) == len(jobs):
            raise ClaudeError(errors[0])
        if errors:
            result["notes"].append(
                f"One of two web searches failed, so some people may be missing. {errors[0]}"
            )
        found = _join(job.result() for job in jobs if not isinstance(job.exception(), ClaudeError))
        progress(f"Checking the pages behind {len(found)} people")
        pages = _pages(t["source_url"] for raw in found for t in raw["traits"])
        kept = [p for raw in found if (p := _from_web(raw, labels, pages))]
        return kept, len(found) - len(kept)

    def from_registry() -> list[dict[str, Any]]:
        # The registries hold researchers, so other searches would only add noise.
        if criteria is None or not (criteria.schools or criteria.degree or criteria.employers):
            return []
        found = find_people(criteria, limit=MAX_PEOPLE, max_records=MAX_REGISTRY_RECORDS)
        result["notes"] += _registry_notes(found)
        return [_from_registry(p) for p in found.people]

    progress("Searching the web, usually two to four minutes")
    with ThreadPoolExecutor(max_workers=2) as pool:
        web_job, registry_job = pool.submit(from_web), pool.submit(from_registry)
        web: list[dict[str, Any]] = []
        try:
            web, result["not_confirmed"] = web_job.result()
        except ClaudeError as exc:
            result["notes"].append(str(exc))
        registry = registry_job.result()

    skip = {_name_key(n) for n in exclude}
    people = [p for p in _combine(web, registry) if _name_key(p["name"]) not in skip]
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
        "title": scrub(f"{h.title} ({where})" if where else h.title),
        "url": h.url,
        "date": str(p.get("published") or "")[:10],
        "check": check,
    }


def _identified(person: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Papers and code fetched by the person's own identifiers, never by name."""
    ids = person.get("identifiers") or {}
    own = (x for x in person.get("links") or [] if x["basis"] == "own")
    github = ids.get("github") or next(
        (x["handle"] for x in own if x["platform"] == "github"), None
    )
    openalex, notes = ids.get("openalex"), []
    if not openalex and ids.get("orcid"):
        author = SOURCES[SourceName.OPENALEX].fetch(f"orcid:{ids['orcid']}")
        openalex = author.payload.get("openalex_id") if author else None
        if not openalex:
            notes.append("OpenAlex returned no record for their ORCID, so papers may be missing.")
    outcomes = fetch_content(ContentRequest(openalex=openalex, github=github))
    failed = [o.label for o in outcomes if not o.status.startswith(("ok", "empty"))]
    items = [_hit_item(h, "record") for o in outcomes for h in o.hits]
    return items, notes + _coverage(failed, [])


def _by_name(name: str) -> tuple[list[dict[str, Any]], list[str]]:
    outcomes = run_sources(NAME_SOURCES, SourceQuery(person=name, description=None, limit=10))
    hits = [h for o in outcomes for h in o.hits if h.kind != "profile"]
    notes = _coverage(
        [SOURCE_NAMES.get(o.source, o.source) for o in outcomes if o.status == "error"],
        [SOURCE_NAMES.get(o.source, o.source) for o in outcomes if o.status == "missing_key"],
    )
    named = [h for h in hits if name_in_text(name, f"{h.title} {h.snippet}")]
    return [_hit_item(h, "open") for h in named], notes


def profile(person: dict[str, Any], progress: Progress = lambda _: None) -> dict[str, Any]:
    """What one person published, plus any further accounts, newest first."""
    name, website = str(person["name"]), _website(str(person.get("website") or ""))
    aliases = [str(a) for a in person.get("aliases") or []]
    org = str(person.get("organization") or "")
    notes: list[str] = []

    def from_web() -> tuple[list[dict[str, Any]], str, list[str]]:
        found = web_content(name, str(person.get("headline") or ""), website, aliases)
        pages = _pages(i["url"] for i in found["items"])
        items = []
        for i in found["items"]:
            if i["url"] not in pages:
                continue
            check = same_person(name, pages[i["url"]], site=website, org=org, aliases=aliases)
            if check != "absent":
                items.append(i | {"title": scrub(i["title"]), "check": check})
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
        for more_items, more_notes in (own_job.result(), name_job.result()):
            items += more_items
            notes += more_notes

    unique: dict[str, dict[str, Any]] = {}
    for item in items:
        if key := page_key(item["url"]):
            unique.setdefault(key, item)
    progress("Collecting their accounts")
    website = website or _website(found_site)
    listed = dict(person.get("listed") or {})
    linked = dict(person.get("linked") or {})
    links = _links(
        {"name": name, "website": website, "profiles": profiles, "listed": listed,
         "linked": linked}
    )  # fmt: skip
    ordered = sorted(unique.values(), key=lambda i: str(i["date"]), reverse=True)
    return {"name": name, "website": website, "links": links, "items": ordered, "notes": notes}
