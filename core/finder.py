"""One search and one profile, as the local page shows them.

Claude suggests people from the open web and the registries add researchers. Nothing Claude says is
shown as confirmed until the cited page has been read here and carries both the name and the quote,
and a second call that sees only those lines agrees that they prove the trait.
Nothing is stored: results live as long as the page that asked for them.
"""

from __future__ import annotations

import dataclasses
import logging
import time
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from typing import Any

from core.ask import ClaudeError, parse_description, proven_claims, web_content, web_people
from core.contact import work_email
from core.content import ContentRequest, fetch_content
from core.engine import run_sources
from core.evidence import (
    HOSTED_SITES,
    Page,
    address_is_theirs,
    check_evidence,
    excerpt,
    handle_matches,
    is_about,
    names_agree,
    names_person,
    same_person,
    scrub,
)
from core.http import SourceError
from core.links import (
    NO_FETCH,
    Link,
    collect_links,
    fetch_page,
    on_host,
    page_accounts,
    page_key,
    profile_link,
    strongest,
)
from core.models import Hit, SourceName, SourceQuery
from core.people import Criteria, PeopleResult, Person, find_people, web_queries
from core.resolve import fold, name_in_text, names_match, org_named, personal_domain
from core.sources import SOURCES
from core.sources.exa import free_search
from core.sources.youtube import channel_videos

log = logging.getLogger("people_finder.finder")

MAX_PEOPLE = 15
MAX_REGISTRY_RECORDS = 60
PAGE_WORKERS = 8
CLAIMS_PER_CHECK = 15
# One web search finds different people each time, so two run at once and their lists are joined.
ANGLES = (
    "events and communities: speaker pages, meetups, podcasts, interviews, groups, and news",
    "work and personal pages: company teams, personal sites, blogs, directories, and "
    "site:linkedin.com/in by role, employer, and city",
)
# Without these words Exa answers a description of people with their profiles.
OPEN_PAGES = "community pages, events, speaker lists and interviews about"
ASK_AGAIN_AFTER = 2.0  # Exa's free search refuses at random, and answers a moment later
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


def own_website(url: str) -> str:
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
        notes.append(f"Only the web search covers these, no key set: {', '.join(names)}.")
    return notes


def _leads(query: str) -> tuple[list[tuple[str, str]], list[str]]:
    """What Exa's free search finds, and a note when it did not answer."""
    for pause in (ASK_AGAIN_AFTER, 0.0):
        try:
            return free_search(query), []
        except Exception as exc:  # one odd answer must not lose the whole search
            log.info("no leads: %s", type(exc).__name__)
            if isinstance(exc, SourceError) and exc.status:
                break  # too many requests, or a refused key: asking again soon makes it worse
            time.sleep(pause)
    return [], _coverage([SOURCE_NAMES[SourceName.EXA]], [])


def _registry_notes(found: PeopleResult) -> list[str]:
    silent = [x for x in found.steps if x.found is None and not x.read and x.note]
    # Exa is asked without a key as well, and `_leads` says when that did not work.
    unkeyed = [x for x in silent if x.note.startswith("missing_key") and x.source != SourceName.EXA]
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


def _work_email(names: Iterable[str], pages: Iterable[Page | None]) -> dict[str, str] | None:
    """The first work email these pages offer, with its page. It is shown and never saved (D28)."""
    names = tuple(names)
    for page in filter(None, pages):
        for name in names:
            if address := work_email(name, page):
                return {"address": address, "page": page.url}
    return None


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
        "spellings": [],
        "headline": "",
        "organization": "",
        "note": "",
        "location": "",
        "website": "",
        "work_email": None,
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


def _known_by(raw: dict[str, Any]) -> dict[str, set[str]]:
    """What tells two people with one name apart: their site, and their handle on each network."""
    out = {"site": _keys([raw["website"]]), "linkedin": _linkedin([*raw["profiles"], *_cited(raw)])}
    for link in filter(None, map(profile_link, raw["profiles"])):
        if link.platform != "podcast":  # one person can host several shows
            out.setdefault(link.platform, set()).add(link.handle.lower())
    return out


def _own_keys(urls: Iterable[str]) -> set[str]:
    """Pages that can tie two entries together. A show has many guests, so it cannot."""
    return {key for key in _keys(urls) if not key.startswith("podcast:")}


def _linkedin(urls: Iterable[str]) -> set[str]:
    return {key for key in _keys(urls) if key.startswith("linkedin:")}


def _same_candidate(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """One person in both lists. Only one LinkedIn of their own excuses a different spelling.

    Two colleagues can share a page, a company account, and all but one accent of their names.
    """
    if not names_agree(a["name"], b["name"]):
        return False
    one, two = _known_by(a), _known_by(b)
    # A page both cite can be a colleague's profile, so it does not count here.
    if _linkedin(a["profiles"]) & _linkedin(b["profiles"]):
        return True
    both = [k for k in one.keys() & two.keys() if one[k] and two[k]]
    if _spelled(a["name"]) != _spelled(b["name"]) or any(not one[k] & two[k] for k in both):
        return False
    if any(_named_after(k, x, a["name"]) for k in both for x in one[k] & two[k]):
        return True  # it is theirs, however each page writes their employer
    pages = [_own_keys([r["website"], *r["profiles"], *_cited(r)]) for r in (a, b)]
    orgs = a["organization"], b["organization"]
    same_org = _spelled(orgs[0]) == _spelled(orgs[1]) or org_named(*orgs) or org_named(*orgs[::-1])
    other_org = all(orgs) and not same_org
    return not other_org and (bool(both) or bool(pages[0] & pages[1]))


def _named_after(kind: str, address: str, name: str) -> bool:
    """Whether a site or handle is made of this name, so no community or employer shares it."""
    if kind == "site":
        return address_is_theirs(name, f"https://{address}")
    return handle_matches(address.removeprefix("linkedin:"), name)


def _spelled(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name).casefold().split())


def _note_namesakes(people: list[dict[str, Any]]) -> None:
    """Say when two entries may be one person, since joining them wrongly would be worse."""
    for p, q in combinations(people, 2):
        words = [sorted(fold(x["name"]).split()) for x in (p, q)]
        mine, theirs = (_linkedin([*x["profiles"], *_cited(x)]) for x in (p, q))
        if words[0] != words[1] or not names_agree(p["name"], q["name"]):
            continue
        if mine and theirs and not mine & theirs:
            continue
        for one, other in ((p, q), (q, p)):
            hint = f"May be the same person as {other['name']} in this list."
            one["note"] = f"{one['note']} {hint}".strip()


def _cited(raw: dict[str, Any]) -> list[str]:
    return [t["source_url"] or "" for t in raw["traits"]]


def _join(lists: Iterable[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One entry per person. People one search kept apart stay apart, and so does an unclear pair.

    Each claim keeps the spelling of the name it was found under: its page is checked for that one.
    """
    out: list[dict[str, Any]] = []
    for found in lists:
        pairs = [(o, raw) for raw in found for o in out if _same_candidate(o, raw)]
        for raw in found:
            spelled = {"name": raw["name"], "aliases": raw["aliases"]}
            traits = [t | spelled for t in raw["traits"]]
            fits = [o for o, r in pairs if r is raw]
            if len(fits) != 1 or sum(o is fits[0] for o, _ in pairs) != 1:
                out.append(raw | {"traits": traits})
                continue
            (same,) = fits
            same["traits"] = [*same["traits"], *traits]
            same["name"] = max(same["name"], raw["name"], key=lambda n: len(fold(n)))
            for key in ("aliases", "profiles"):
                same[key] = [*same[key], *raw[key]]
            for key in ("headline", "organization", "location", "website"):
                same[key] = same[key] or raw[key]
            if raw["note"] not in same["note"]:
                same["note"] = f"{same['note']} {raw['note']}".strip()
    return out


def _rated(
    raw: dict[str, Any], labels: Sequence[str], pages: dict[str, Page | None]
) -> dict[str, Any]:
    """The candidate with only the claims that can be shown, each with what its page supports."""
    traits = []
    for t in raw["traits"]:
        url, at = t["source_url"], t["trait"] - 1
        if t["status"] == "unknown" or url not in pages or not 0 <= at < len(labels):
            continue
        page = pages[url]
        check = check_evidence(t["name"], t["quote"], page, t["aliases"])
        lines = excerpt(t["name"], t["quote"], page, t["aliases"]) if page else ""
        traits.append(t | {"check": check, "excerpt": lines})
    return raw | {"traits": traits}


def _second_check(rated: list[dict[str, Any]], labels: Sequence[str]) -> list[str]:
    """Lower the claims whose own lines do not prove the trait. It never raises one (D27).

    Only a met trait can count as confirmed, so a partial match or a mismatch is left as it is.
    """
    every = [t for raw in rated for t in raw["traits"]]
    found = [t for t in every if t["status"] == "met" and t["check"] == "checked"]
    batches = [found[i : i + CLAIMS_PER_CHECK] for i in range(0, len(found), CLAIMS_PER_CHECK)]

    def ask(batch: list[dict[str, Any]]) -> frozenset[int]:
        shown = ("name", "quote", "excerpt")
        return proven_claims(
            [{"trait": labels[t["trait"] - 1]} | {k: t[k] for k in shown} for t in batch]
        )

    with ThreadPoolExecutor(max_workers=PAGE_WORKERS) as pool:
        jobs = [pool.submit(ask, batch) for batch in batches]
    notes = []
    for batch, job in zip(batches, jobs, strict=True):
        error = job.exception()
        proven = frozenset() if error else job.result()
        for i, t in enumerate(batch):
            if i not in proven:
                t["check"] = "page"
        if error:
            notes.append(f"The second check failed, so fewer facts are confirmed. {_reason(error)}")
    return list(dict.fromkeys(notes))


def _from_web(
    raw: dict[str, Any], labels: Sequence[str], pages: dict[str, Page | None]
) -> dict[str, Any] | None:
    """A candidate with each claim checked, or None when no cited page supports them at all."""
    name = scrub(raw["name"])
    traits = [_unknown(label) for label in labels]
    doubts = [scrub(raw["note"])]
    for t in raw["traits"]:
        url, at, check = t["source_url"], t["trait"] - 1, t["check"]
        claim = {
            "label": labels[at],
            "status": t["status"],
            "evidence": scrub(t["quote"]),
            "source_url": url,
            "check": check,
        }
        # A trait can come back twice, and the better supported answer stays.
        shown = traits[at]
        if TRUST.get(check, 0.0) > TRUST.get(shown["check"], 0.0):
            traits[at] = claim
        elif {check, shown["check"]} <= CONFIRMED and t["status"] != shown["status"]:
            doubts.append(f'On "{labels[at]}", another page says "{claim["evidence"]}" ({url}).')
    if not name or all(t["status"] == "unknown" for t in traits):
        return None
    # A GitHub profile under their name that carries the quote is theirs, and so is what it lists.
    proven = {str(t["source_url"]) for t in traits if t["check"] in ("checked", "page")}
    spellings = {name, *(t["name"] for t in raw["traits"])}
    about = {
        u: page
        for u in sorted(proven)
        if (page := pages[u]) and any(is_about(n, page) for n in spellings)
    }
    github = {u: u for u in about if (x := profile_link(u)) and x.platform == "github"}
    # A speaker or mentor profile about them often links the accounts their own site would.
    linked = {
        x.url: u for u, page in about.items() if u not in github for x in page_accounts(name, page)
    }
    return _person(
        name,
        traits,
        aliases=list(dict.fromkeys(scrub(a) for a in raw["aliases"])),
        spellings=sorted({scrub(n) for n in spellings} - {name}),
        headline=scrub(raw["headline"]),
        organization=scrub(raw["organization"]),
        note=" ".join(filter(None, doubts)),
        listed=github,
        linked=linked,
        location=scrub(raw["location"]),
        website=own_website(raw["website"]),
        work_email=_work_email(sorted(spellings), (pages[u] for u in sorted(proven))),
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
    website = next((u for u in listed if own_website(u) and not profile_link(u)), "")
    return _person(
        p.entity.display_name,
        traits,
        headline=scrub(next((h.snippet for h in p.entity.hits if h.snippet), "")),
        website=website,
        listed=listed,
        identifiers={k: handles[k] for k in ("orcid", "openalex", "github") if k in handles},
    )


def _marks(p: dict[str, Any]) -> set[str]:
    """What identifies this person beyond a name. A university's or employer's host does not."""
    domain = personal_domain(p["website"])
    own = {domain} if domain and _named_after("site", domain, p["name"]) else set()
    keys = _own_keys([p["website"], *p["profiles"], *p["listed"]])
    # A site's front page counts only under their name, in full or as in "lan.dev".
    names = fold(p["name"]).split()
    return own | {
        k
        for k in keys
        if "/" in k or ":" in k or k.split(".")[0] in names or _named_after("site", k, p["name"])
    }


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
    found: list[Link] = []
    # Their own site may use a shorter spelling than the page that named them in full.
    names = (p["name"], *p["spellings"])
    for name in names:
        try:
            found += collect_links(
                name, p["website"], p["profiles"], listed=p["listed"], linked=p["linked"],
                spellings=names,
            )  # fmt: skip
        except Exception as exc:  # one odd page must not lose the whole result
            log.warning("links failed: %s", type(exc).__name__)
    return [dataclasses.asdict(x) for x in strongest(found)]


def _refusal(parsed: dict[str, Any]) -> str:
    if not parsed["decline"]:
        return ""
    reason = scrub(parsed["decline_reason"]).strip('"')
    return reason or "This looks like a search for one private person or a minor."


def refusal(request: str) -> str:
    """Why this request about one named person must not be looked into, or nothing."""
    return _refusal(parse_description(request))


def _reason(error: BaseException) -> str:
    if isinstance(error, ClaudeError):
        return str(error)
    log.warning("web search failed: %s", type(error).__name__)
    return f"Unexpected {type(error).__name__}."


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
    if reason := _refusal(parsed):
        result["declined"] = reason
        return result
    criteria = _criteria(parsed)
    profiles = web_queries(criteria)[:1] if criteria else []
    result["web_searches"] = profiles

    def leads() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        # Profiles are searched without the background asked for, which would only match names, and
        # without `like`, whose headline can name one.
        wanted = " ".join(filter(None, (description, like)))
        queries = [f"{OPEN_PAGES}: {wanted}", *(f"category:people {q}" for q in profiles)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(_leads, queries))
        result["notes"] += dict.fromkeys(note for _, notes in answers for note in notes)
        found = answers[0][0]
        pages = [x for x in found if not (profile_link(x[0]) or on_host(x[0], NO_FETCH))]
        return pages, [x for more, _ in answers[1:] for x in more]

    def from_web() -> tuple[list[dict[str, Any]], int]:
        given = leads()
        with ThreadPoolExecutor(max_workers=len(ANGLES)) as pool:
            jobs = [
                pool.submit(web_people, description, labels, angle=angle, exclude=exclude,
                            like=like, leads=found)
                for angle, found in zip(ANGLES, given, strict=True)
            ]  # fmt: skip
        errors = [_reason(e) for job in jobs if (e := job.exception())]
        if len(errors) == len(jobs):
            raise ClaudeError(errors[0])
        if errors:
            result["notes"].append(
                f"One of two web searches failed, so some people may be missing. {errors[0]}"
            )
        found = _join(job.result() for job in jobs if not job.exception())
        progress(f"Checking the pages behind {len(found)} people")
        pages = _pages(t["source_url"] for raw in found for t in raw["traits"])
        failed = 0

        def each[T](step: Callable[..., T], people: list[dict[str, Any]]) -> list[T]:
            nonlocal failed
            done = []
            for raw in people:
                try:
                    done.append(step(raw, labels, pages))
                except Exception as exc:  # one odd page must not lose everyone else
                    log.warning("person not checked: %s", type(exc).__name__)
                    failed += 1
            return done

        rated = each(_rated, found)
        result["notes"] += _second_check(rated, labels)
        kept = [person for person in each(_from_web, rated) if person]
        if failed:
            who = "1 person" if failed == 1 else f"{failed} people"
            verb = "is" if failed == 1 else "are"
            result["notes"].append(f"{who} could not be checked and {verb} missing here.")
        return kept, len(found) - len(kept) - failed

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
        registry: list[dict[str, Any]] = []
        try:
            registry = registry_job.result()
        except Exception as exc:  # the web results must survive one odd record
            log.warning("registries failed: %s", type(exc).__name__)
            result["notes"].append("The research registries failed, so people may be missing.")

    skip = {_name_key(n) for n in exclude}
    people = [p for p in _combine(web, registry) if _name_key(p["name"]) not in skip]
    people.sort(key=lambda p: (-p["score"], p["name"]))
    if (more := len(people) - MAX_PEOPLE) > 0:
        result["notes"].append(f"{more} more people matched less well and are not shown.")
    people = people[:MAX_PEOPLE]
    _note_namesakes(people)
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
    name, website = str(person["name"]), own_website(str(person.get("website") or ""))
    aliases = [str(a) for a in person.get("aliases") or []]
    org = str(person.get("organization") or "")
    notes: list[str] = []
    about_them: list[Page | None] = []
    at_work: list[str] = []

    def from_web() -> tuple[list[dict[str, Any]], str, list[str]]:
        headline = str(person.get("headline") or "")
        leads, busy = _leads(f"{name}, {headline}: podcast, interview, talk, video, or article")
        notes.extend(busy)
        found = web_content(name, headline, website, aliases, leads=leads)
        pages = _pages(i["url"] for i in found["items"])
        for url, page in _pages([str(found.get("work_page") or "")]).items():
            about_them.append(page)
            if not page or names_person(name, page, aliases) != "absent":
                at_work.append(url)
        items = []
        for i in found["items"]:
            if i["url"] not in pages:
                continue
            check = same_person(name, pages[i["url"]], site=website, org=org, aliases=aliases)
            if check == "checked":
                about_them.append(pages[i["url"]])
            if check != "absent":
                shown = {"title": scrub(i["title"]), "date": scrub(i["date"]), "check": check}
                items.append(i | shown)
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

    progress("Collecting their accounts")
    website = website or own_website(found_site)
    email = person.get("work_email") or _work_email(
        [name, *(person.get("spellings") or [])], [*_pages([website]).values(), *about_them]
    )
    listed = dict(person.get("listed") or {})
    linked = dict(person.get("linked") or {})
    links = _links(
        {"name": name, "website": website, "profiles": profiles, "listed": listed,
         "linked": linked, "spellings": person.get("spellings") or []}
    )  # fmt: skip
    for channel in (x for x in links if x["platform"] == "youtube"):
        own = channel["basis"] == "own"
        try:
            videos = [
                _hit_item(h, "record" if own else "open") for h in channel_videos(channel["url"])
            ]
        except Exception as exc:  # one odd feed must not lose the whole profile
            log.info("no channel videos: %s", type(exc).__name__)
            notes += _coverage([SOURCE_NAMES[SourceName.YOUTUBE]], [])
            continue
        items = [*videos, *items] if own else [*items, *videos]
    unique: dict[str, dict[str, Any]] = {}
    for item in items:
        if key := page_key(item["url"]):
            unique.setdefault(key, item)
    ordered = sorted(unique.values(), key=lambda i: str(i["date"]), reverse=True)
    return {
        "name": name, "website": website, "work_email": email, "work_page": "".join(at_work),
        "links": links, "items": ordered, "notes": notes,
    }  # fmt: skip
