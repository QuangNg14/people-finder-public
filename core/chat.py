"""The search and profile of the local page, shaped for a conversation with Claude.

People found are remembered only in this process, so a follow-up can name one by `id` without
repeating what is known. Nothing is saved here; Claude Code keeps its own transcript of the chat.
"""

from __future__ import annotations

import re
import threading
import uuid
from collections import OrderedDict
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

from core.finder import own_website, profile, refusal, search
from core.links import profile_link

MAX_DESCRIPTION = 2000
MAX_REMEMBERED = 300
HOW_SURE = {
    "checked": "quote found",
    "record": "public record",
    "page": "on the page, check what it says about them",
    "open": "not confirmed, open the page",
}
HOW_FOUND = {
    "own": "they list it",
    "site": "linked on a page about them, may be someone else's",
    "search": "found by search, check it is them",
}
CONTENT_CHECK = {"checked": "about them", "record": "from their own account"}
# Run by the user in their own signed-in browser. This tool never opens a social network.
OWN_SEARCHES = {
    "linkedin": "https://www.linkedin.com/search/results/people/?keywords=",
    "facebook": "https://www.facebook.com/search/people/?q=",
    "instagram": "https://www.google.com/search?q=site%3Ainstagram.com+",
    "threads": "https://www.threads.com/search?serp_type=default&filter=profiles&q=",
    "x": "https://x.com/search?f=user&q=",
    "youtube": "https://www.youtube.com/results?search_query=",
    # One page for every network, so none of them has to be opened to see who is there.
    "google": "https://www.google.com/search?q=site%3Alinkedin.com%2Fin+OR+site%3Afacebook.com"
    "+OR+site%3Ainstagram.com+OR+site%3Athreads.com+OR+site%3Ax.com+",
}

# Also a mistyped id, but not a name such as "P-Thanh Example".
_LIKE_ID = re.compile(r"p-(?:\S*|[0-9a-f\s]*)")
_people: OrderedDict[str, dict[str, Any]] = OrderedDict()
_lock = threading.Lock()


def _remember(person: dict[str, Any]) -> str:
    # Random, so an id from an earlier session can never point at a different person.
    key = f"p-{uuid.uuid4().hex[:10]}"
    with _lock:
        _people[key] = person
        while len(_people) > MAX_REMEMBERED:
            _people.popitem(last=False)
    return key


def _recall(key: str) -> dict[str, Any] | None:
    """The person behind an id, or None when this is not an id."""
    key = key.strip().lower()
    if not _LIKE_ID.fullmatch(key):
        return None
    with _lock:
        person = _people.get(key)
    if person is None:
        raise ValueError(
            "Nobody has that id now, maybe because it is from an earlier session. "
            "Search again, or give their name."
        )
    return person


def _accounts(links: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"platform": x["platform"], "url": x["url"], "how_found": HOW_FOUND[x["basis"]]}
        for x in links
    ]


def _trait(t: dict[str, Any]) -> dict[str, Any]:
    if t["status"] == "unknown":
        return {"trait": t["label"], "status": "not found"}
    # Only a met trait went through the second check, so only that may say "quote found" (D27).
    check = "page" if t["check"] == "checked" and t["status"] != "met" else t["check"]
    return {
        "trait": t["label"],
        "status": t["status"],
        "how_sure": HOW_SURE.get(check, HOW_SURE["open"]),
        "quote": t["evidence"],
        "page": t["source_url"],
    }


def _email(found: dict[str, Any]) -> dict[str, Any]:
    return {key: found[key] for key in ("work_email", "work_page") if found.get(key)}


def _card(p: dict[str, Any]) -> dict[str, Any]:
    shown = {key: p[key] for key in ("name", "headline", "location", "note", "website") if p[key]}
    records = [t for t in p.get("registry_traits") or [] if t["status"] != "unknown"]
    return {
        "id": _remember(p),
        **shown,
        **_email(p),
        "match": f"{p['confirmed']} of {p['of']} confirmed, {p['to_check']} to check",
        "traits": [_trait(t) for t in (*p["traits"], *records)],
        "accounts": _accounts(p["links"]),
    }


def search_people(
    description: str, like: str | None = None, exclude: Sequence[str] = ()
) -> dict[str, Any]:
    if not 0 < len(description.strip()) <= MAX_DESCRIPTION:
        raise ValueError(f"Describe who to look for, in up to {MAX_DESCRIPTION} characters.")
    names = [known["name"] if (known := _recall(x)) else x for x in exclude]
    if like and (person := _recall(like)):
        like = ", ".join(filter(None, (person["headline"], person["location"])))
        names.append(person["name"])
    elif like and (declined := refusal(like)):
        return {"looked_for": [], "declined": declined, "people": []}
    found = search(description.strip(), like=like or None, exclude=names)
    return {
        "looked_for": found["traits"],
        "declined": found["declined"],
        "people": [_card(p) for p in found["people"]],
        "dropped_without_evidence": found["not_confirmed"],
        "search_in_your_own_accounts": {k: f"{v}NAME" for k, v in OWN_SEARCHES.items()},
        "notes": found["notes"],
    }


def person_content(person: str, headline: str = "", website: str = "") -> dict[str, Any]:
    known = _recall(person)
    about = dict(known or {"name": person.strip(), "headline": "", "website": ""})
    if not about["name"]:
        raise ValueError("Give the id of someone found, or a name.")
    # What the user says about someone already found wins over what the search saw.
    about["headline"] = headline.strip() or about["headline"]
    site = website.strip()
    if site and "://" not in site:
        site = f"https://{site}"
    unused = []
    if profile_link(site):
        about["profiles"] = [*(about.get("profiles") or []), site]
    elif own_website(site):
        about["website"] = site
    elif site:
        unused = ["The website given was not used: it is not a personal site or profile."]
    request = f"What {about['name']} has published, and their public accounts. {about['headline']}"
    declined = "" if known else refusal(request)
    if declined:
        return {"name": about["name"], "declined": declined, "accounts": [], "content": []}
    found = profile(about)
    name = str(found["name"])
    # Google looks everywhere at once, so the employer keeps namesakes out.
    who = {"google": " ".join(filter(None, (name, about.get("organization"))))}
    return {
        "name": name,
        "declined": "",
        "website": found["website"],
        **_email(found),
        "accounts": _accounts(found["links"]),
        "content": [
            {key: i[key] for key in ("kind", "title", "url", "date")}
            | {"how_sure": CONTENT_CHECK.get(i["check"], "check it is them")}
            for i in found["items"]
        ],
        "search_in_your_own_accounts": {
            k: v + quote(who.get(k, name)) for k, v in OWN_SEARCHES.items()
        },
        "notes": [*unused, *found["notes"]],
    }
