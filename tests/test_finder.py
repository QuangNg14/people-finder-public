"""Search and profile assembly. Claude and the network are faked; every person is invented."""

from __future__ import annotations

from typing import Any

import pytest

from core import finder
from core.ask import ClaudeError
from core.links import Link, Page
from core.models import SourceName as S
from core.people import Criteria, PeopleResult, judge
from core.resolve import resolve_identity
from tests.helpers import hit

FILLER = "Nothing to see in this sentence, it only makes the page long enough. " * 5
PARSED: dict[str, Any] = {
    "decline": False,
    "decline_reason": '""',
    "traits": ["Founder of a developer tool", "Based in Vietnam"],
    "schools": [],
    "degree": "",
    "fields": [],
    "employers": [],
    "locations": ["Vietnam"],
    "backgrounds": [],
    "keywords": ["developer tools"],
}
TEAM = "https://example.org/team"


def _candidate(name: str, *quotes: str, url: str = TEAM, **over: Any) -> dict[str, Any]:
    return {
        "name": name,
        "headline": "Founder, Example Tools",
        "location": "Hanoi, Vietnam",
        "website": "",
        "profiles": [],
        "aliases": [],
        "note": "",
        "traits": [
            {"trait": i, "status": "met", "quote": q, "source_url": url}
            for i, q in enumerate(quotes, 1)
        ],
    } | over


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What Claude, the web pages, and the registries will answer."""
    w: dict[str, Any] = {"parsed": dict(PARSED), "people": [], "pages": {}, "registry": [],
                         "asked": [], "criteria": []}  # fmt: skip

    def web(description: str, traits: list[str], **kw: Any) -> list[dict[str, Any]]:
        w["asked"].append((description, traits, kw))
        if isinstance(w["people"], Exception):
            raise w["people"]
        return list(w["people"])

    def registry(criteria: Criteria, **_: Any) -> PeopleResult:
        w["criteria"].append(criteria)
        people = [judge(e, criteria) for e in resolve_identity(w["registry"])]
        return PeopleResult(criteria, people, [], not_shown=0)

    monkeypatch.setattr(finder, "parse_description", lambda _: w["parsed"])
    monkeypatch.setattr(finder, "web_people", web)
    monkeypatch.setattr(finder, "find_people", registry)
    monkeypatch.setattr(finder, "fetch_page", lambda url: w["pages"].get(url))
    monkeypatch.setattr(finder, "collect_links", lambda *_, **__: [])
    return w


def _team(text: str) -> Page:
    return Page(TEAM, "Team", f"{text} {FILLER}", "")


def test_a_claim_counts_only_when_the_page_shows_it(world: dict[str, Any]) -> None:
    world["people"] = [
        _candidate("Lan Example", "co-founder of Example Tools", "lives in Hanoi, Vietnam")
    ]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    r = finder.search("developer tool founders in Vietnam")
    (p,) = r["people"]
    assert [t["check"] for t in p["traits"]] == ["checked", "open"]
    assert (p["confirmed"], p["of"]) == (1, 2)


def test_a_github_profile_that_proves_a_trait_is_their_own(world: dict[str, Any]) -> None:
    url = "https://github.com/lanexample"
    world["people"] = [_candidate("Lan Example", "building Example Tools", url=url)]
    world["pages"][url] = Page(
        url, "lanexample (Lan Example)", f"building Example Tools {FILLER}", ""
    )
    (p,) = finder.search("x")["people"]
    assert p["listed"] == {url: url}


def test_a_person_no_cited_page_names_is_dropped_and_counted(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Madeup Person", "founder", "in Vietnam")]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    r = finder.search("x")
    assert r["people"] == [] and r["not_confirmed"] == 1


def test_a_person_without_any_link_is_dropped(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Lan Example", "founder", "in Vietnam", url="")]
    r = finder.search("x")
    assert r["people"] == [] and r["not_confirmed"] == 1


def test_missing_traits_show_as_unknown_not_as_a_no(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    (p,) = finder.search("x")["people"]
    assert p["traits"][1] == {
        "label": "Based in Vietnam", "status": "unknown", "evidence": "", "source_url": None,
        "check": None,
    }  # fmt: skip


def test_more_confirmed_traits_come_first(world: dict[str, Any]) -> None:
    world["people"] = [
        _candidate("Minh Sample", "designer at Example", "in Danang"),
        _candidate("Lan Example", "co-founder of Example Tools", "based in Hanoi"),
    ]
    world["pages"][TEAM] = _team(
        "Lan Example is co-founder of Example Tools, based in Hanoi. Minh Sample is here too."
    )
    assert [p["name"] for p in finder.search("x")["people"]] == ["Lan Example", "Minh Sample"]


def test_a_declined_request_searches_nothing(world: dict[str, Any]) -> None:
    world["parsed"] |= {"decline": True, "decline_reason": "This is about one private person."}
    r = finder.search("find my ex")
    assert r["declined"] and r["people"] == [] and world["asked"] == []


def test_an_empty_reason_in_quotes_does_not_stop_the_search(world: dict[str, Any]) -> None:
    r = finder.search("developer tool founders in Vietnam")
    assert r["declined"] == "" and len(world["asked"]) == 1


def test_registries_run_only_for_school_degree_or_employer(world: dict[str, Any]) -> None:
    finder.search("developer tool founders in Vietnam")
    assert world["criteria"] == []
    world["parsed"] |= {"schools": ["Example University"], "degree": "phd"}
    finder.search("PhDs from Example University")
    assert world["criteria"][0].schools == ("Example University",)


def test_registry_people_and_web_people_with_one_shared_link_are_one_person(
    world: dict[str, Any],
) -> None:
    orcid = "https://orcid.org/0000-0002-1825-0097"
    world["parsed"] |= {"schools": ["Example University"]}
    school = {"org": "Example University", "city": None, "region": None, "country": None,
              "title": "PhD", "department": None, "start": None, "end": None}  # fmt: skip
    world["registry"] = [
        hit(S.ORCID, orcid, "Lan Example", orcid="0000-0002-1825-0097", education=[school],
            links=["https://lan.example.org"])
    ]  # fmt: skip
    world["people"] = [
        _candidate(
            "Lan Example", "co-founder of Example Tools", website="https://lan.example.org/"
        ),
        _candidate("Lan Example", "co-founder of Example Tools", website="https://other.example"),
    ]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    people = finder.search("x")["people"]
    assert len(people) == 2  # the same-name person with a different site is not merged
    merged = next(p for p in people if p["website"] == "https://lan.example.org/")
    assert merged["identifiers"]["orcid"] == "0000-0002-1825-0097"


def test_one_failing_side_does_not_lose_the_other(world: dict[str, Any]) -> None:
    world["parsed"] |= {"schools": ["Example University"]}
    world["people"] = ClaudeError("Claude took longer than 420 seconds.")
    r = finder.search("x")
    assert any("420" in n for n in r["notes"])


def test_similar_search_leaves_out_people_already_shown(world: dict[str, Any]) -> None:
    finder.search("x", exclude=["Lan Example"], like="Founder, Example Tools")
    kw = world["asked"][0][2]
    assert kw["exclude"] == ["Lan Example"] and kw["like"] == "Founder, Example Tools"
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    assert finder.search("x", exclude=["lan example"])["people"] == []


def test_profile_content_must_name_the_person(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    talk, other = "https://conf.example/talk", "https://conf.example/other"
    monkeypatch.setattr(
        finder,
        "web_content",
        lambda *_: {
            "website": "",
            "profiles": ["https://www.linkedin.com/in/lan-example"],
            "items": [
                {"kind": "talk", "title": "Shipping tools", "url": talk, "date": "2026-05"},
                {"kind": "talk", "title": "Shoes", "url": other, "date": ""},
                {"kind": "talk", "title": "Bad", "url": "javascript:alert(1)", "date": ""},
            ],
        },
    )
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    monkeypatch.setattr(
        finder,
        "collect_links",
        lambda name, site, urls, **_: [Link("linkedin", u, "l") for u in urls],
    )
    world["pages"] = {
        talk: Page(talk, "Talk", f"Lan Example on shipping tools. {FILLER}", ""),
        other: Page(other, "Shoes", FILLER, ""),
    }
    r = finder.profile({"name": "Lan Example", "headline": "Founder", "website": ""})
    assert [(i["title"], i["check"]) for i in r["items"]] == [("Shipping tools", "checked")]
    assert r["links"][0]["platform"] == "linkedin"
