"""Search and profile assembly. Claude and the network are faked; every person is invented."""

from __future__ import annotations

from typing import Any

import pytest

from core import finder
from core.ask import ClaudeError
from core.evidence import Page, check_evidence, excerpt
from core.http import SourceError
from core.links import Link
from core.models import Hit
from core.models import SourceName as S
from core.people import Criteria, PeopleResult, SearchStep, judge
from core.resolve import resolve_identity
from core.sources import SOURCES
from core.sources.base import SourceOutcome, make_hit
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
        "organization": "Example Tools",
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
    w: dict[str, Any] = {"parsed": dict(PARSED), "people": [], "more": [], "pages": {},
                         "registry": [], "asked": [], "criteria": [], "steps": [], "leads": [],
                         "free": [], "claims": [], "refused": ()}  # fmt: skip

    def web(description: str, traits: list[str], **kw: Any) -> list[dict[str, Any]]:
        w["asked"].append((description, traits, kw))
        answer = w["people"] if kw["angle"] == finder.ANGLES[0] else w["more"]
        if isinstance(answer, Exception):
            raise answer
        return list(answer)

    def registry(criteria: Criteria, **_: Any) -> PeopleResult:
        w["criteria"].append(criteria)
        people = [judge(e, criteria) for e in resolve_identity(w["registry"])]
        return PeopleResult(criteria, people, w["steps"], not_shown=0)

    def free(query: str) -> list[tuple[str, str]]:
        w["free"].append(query)
        if isinstance(w["leads"], Exception):
            raise w["leads"]
        return list(w["leads"])

    def proven(claims: list[dict[str, Any]]) -> frozenset[int]:
        w["claims"] += claims
        if isinstance(w["refused"], Exception):
            raise w["refused"]
        return frozenset(i for i, c in enumerate(claims) if c["excerpt"] not in w["refused"])

    monkeypatch.setattr(finder, "proven_claims", proven)
    monkeypatch.setattr(finder, "free_search", free)
    monkeypatch.setattr(finder, "ASK_AGAIN_AFTER", 0.0)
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


def test_a_requirement_missing_from_the_traits_is_put_back(world: dict[str, Any]) -> None:
    world["parsed"] |= {
        "traits": ["Product manager", "Based in H\u00e0 N\u1ed9i"],
        "locations": ["Hanoi", "Ha Noi"],
        "backgrounds": ["Vietnamese", "Viet"],
        "schools": ["Example University"],
    }
    expected = ["Product manager", "Based in H\u00e0 N\u1ed9i", "Example University", "Vietnamese"]
    assert finder.search("x")["traits"] == expected


def test_a_declined_request_searches_nothing(world: dict[str, Any]) -> None:
    world["parsed"] |= {"decline": True, "decline_reason": "This is about one private person."}
    r = finder.search("find my ex")
    assert r["declined"] and r["people"] == [] and world["asked"] == []


@pytest.mark.parametrize("reason", ["", '""'])
def test_a_declined_request_always_says_so(world: dict[str, Any], reason: str) -> None:
    world["parsed"] |= {"decline": True, "decline_reason": reason}
    assert "private person" in finder.search("find my ex")["declined"]


def test_a_company_page_on_github_is_not_the_founders(world: dict[str, Any]) -> None:
    url = "https://github.com/exampletools"
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools", url=url)]
    text = f"Lan Example is co-founder of Example Tools. {FILLER}"
    world["pages"][url] = Page(url, "Example Tools \u00b7 GitHub", text, "")
    (p,) = finder.search("x")["people"]
    assert p["traits"][0]["check"] == "checked" and p["listed"] == {}


def test_a_weaker_second_answer_does_not_replace_a_checked_one(world: dict[str, Any]) -> None:
    other = "https://example.org/other"
    person = _candidate("Lan Example", "co-founder of Example Tools")
    person["traits"].append(
        {"trait": 1, "status": "partial", "quote": "made up words here", "source_url": other}
    )
    world["people"] = [person]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    (p,) = finder.search("x")["people"]
    assert (p["traits"][0]["status"], p["traits"][0]["check"]) == ("met", "checked")


@pytest.mark.parametrize(
    "contact",
    [
        "mailto:lan@example.org",
        "https://zalo.me/0900000000",
        "https://wa.me/84900000000",
        "https://signal.me/#p/+84900000000",
        "https://line.me/ti/p/lan",
        "tel:1",
    ],
)
def test_a_contact_link_is_never_a_website(world: dict[str, Any], contact: str) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools", website=contact)]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    (p,) = finder.search("x")["people"]
    assert p["website"] == ""
    record = "https://orcid.org/0000-0002-1825-0097"
    world["parsed"] |= {"schools": ["Example University"]}
    school = {"org": "Example University", "city": None, "region": None, "country": None,
              "title": "PhD", "department": None, "start": None, "end": None}  # fmt: skip
    world["people"] = []
    world["registry"] = [
        hit(S.ORCID, record, "Lan Example", snippet="Reach me: lan@example.org", education=[school],
            links=[contact, "https://[bad"])
    ]  # fmt: skip
    (p,) = finder.search("x")["people"]
    assert p["website"] == "" and "@" not in p["headline"] and contact not in p["listed"]
    world["registry"], world["people"] = (
        [],
        [_candidate("Lan Example", "call her now", url=contact)],
    )
    assert finder.search("x")["people"] == []


@pytest.mark.parametrize(
    ("site", "kept"),
    [
        ("https://lanexample.github.io/", True),
        ("https://lan.substack.com", True),
        ("https://medium.com/@lan", True),
        ("https://linktr.ee/lanexample", True),
        ("https://sites.google.com/view/lan", True),
        ("https://medium.com/", False),
        ("https://www.linkedin.com/in/lan", False),
        ("https://www.google.com/search?q=lan", False),
        ("https://github.com/lan", False),
    ],
)
def test_a_personal_page_on_a_shared_service_is_a_website(
    world: dict[str, Any], site: str, kept: bool
) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools", website=site)]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    (p,) = finder.search("x")["people"]
    assert p["website"] == (site if kept else "")


def test_a_source_that_failed_is_named(world: dict[str, Any]) -> None:
    world["parsed"] |= {"schools": ["Example University"]}
    world["steps"] = [
        SearchStep(S.ORCID, "q", 40, 40),
        SearchStep(S.ORCID, "open full records", 40, 0, "40 possible people; 9 failed (503)"),
        SearchStep(S.OPENALEX, "", None, 0, "skipped: only useful with both"),
        SearchStep(S.EXA, "q", None, 0, "missing_key (set EXA_API_KEY)"),
        SearchStep(S.EXA, "q", None, 0, "empty"),
    ]
    notes = finder.search("x")["notes"]
    assert notes == [
        "No answer from ORCID, so some results may be missing.",
    ]


def test_profiles_are_never_searched_by_nationality(world: dict[str, Any]) -> None:
    lan, team = "https://www.linkedin.com/in/lan-example", "https://example.org/team"
    world["parsed"] |= {"backgrounds": ["Vietnamese"], "keywords": ["product manager"],
                        "locations": ["Singapore"]}  # fmt: skip
    world["leads"] = [(lan, "Lan"), (team, "Team")]
    finder.search("Vietnamese product managers in Singapore")
    assert sorted(world["free"]) == [
        "category:people based in Singapore, product manager",
        "community pages, events, speaker lists and interviews about: "
        "Vietnamese product managers in Singapore",
    ]
    given = {kw["angle"]: [url for url, _ in kw["leads"]] for _, _, kw in world["asked"]}
    assert given == {finder.ANGLES[0]: [team], finder.ANGLES[1]: [lan, team]}


def test_a_similar_persons_background_never_reaches_the_profile_search(
    world: dict[str, Any],
) -> None:
    finder.search("founders in Vietnam", like="President, Example Vietnamese Association")
    profiles, pages = sorted(world["free"])
    assert "Association" not in profiles and pages.endswith("Example Vietnamese Association")


@pytest.mark.parametrize("path", [
    "linkedin.com/in/lan-example/details/experience", "linkedin.com/posts/lan-example_hello-1",
    "facebook.com/people/Lan-Example/100", "github.com/lanexample", "bsky.app/profile/lan.example",
])  # fmt: skip
def test_profiles_found_by_the_open_question_are_not_passed_on(
    world: dict[str, Any], path: str
) -> None:
    world["leads"] = [(f"https://www.{path}", "Lan"), (TEAM, "Team")]
    finder.search("founders in Vietnam")
    given = {kw["angle"]: [url for url, _ in kw["leads"]] for _, _, kw in world["asked"]}
    assert given[finder.ANGLES[0]] == [TEAM]


def test_a_free_search_that_refuses_once_is_asked_again(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    refusals = [SourceError("exa", "busy")]

    def free(_: str) -> list[tuple[str, str]]:
        if refusals:
            raise refusals.pop()
        return [(TEAM, "Team")]

    monkeypatch.setattr(finder, "free_search", free)
    assert finder._leads("founders in Vietnam") == ([(TEAM, "Team")], [])


def test_exa_is_not_asked_again_after_an_error_status(world: dict[str, Any]) -> None:
    world["leads"] = SourceError("exa", "HTTP 429", 429)  # it may ask for a longer wait
    assert finder._leads("founders in Vietnam")[1] and len(world["free"]) == 1


@pytest.mark.parametrize("error", [TypeError("null text"), AttributeError("a list")])
def test_an_odd_answer_from_the_free_search_loses_nothing_else(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    world["leads"] = error
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    note = "No answer from Exa, so some results may be missing."
    r = finder.search("x")
    assert (len(r["people"]), r["notes"]) == (1, [note])
    nothing = {"website": "", "profiles": [], "items": []}
    monkeypatch.setattr(finder, "web_content", lambda *_, **__: nothing)
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    assert finder.profile({"name": "Lan Example"})["notes"] == [note]


def test_a_busy_free_search_is_mentioned_once_and_loses_nothing_else(world: dict[str, Any]) -> None:
    world["leads"] = SourceError("exa", "busy")
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    r = finder.search("developer tool founders in Vietnam")
    assert len(r["people"]) == 1
    assert r["notes"] == ["No answer from Exa, so some results may be missing."]


def test_names_in_other_scripts_are_not_all_the_same(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("\u5c71\u7530 \u4f8b", "co-founder of Example Tools")]
    found = finder.search("x", exclude=["\u4f50\u85e4 \u4f8b"])["people"]
    assert [p["name"] for p in found] == ["\u5c71\u7530 \u4f8b"]


def test_an_empty_reason_in_quotes_does_not_stop_the_search(world: dict[str, Any]) -> None:
    r = finder.search("developer tool founders in Vietnam")
    assert r["declined"] == "" and world["asked"]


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


@pytest.mark.parametrize(
    ("name", "listed"),
    [
        ("Lan Example", "https://people.example.edu/faculty/lan-example"),  # one host, two pages
        ("Minh Sample", "https://people.example.edu/staff/lan-example-2"),  # one page, two names
        ("Lan Example", "https://podcasts.apple.com/us/podcast/talks/id5"),  # guests of one show
    ],
)
def test_a_registry_person_needs_the_same_name_and_the_same_page(
    world: dict[str, Any], name: str, listed: str
) -> None:
    page = "https://people.example.edu/staff/lan-example-2"
    world["parsed"] |= {"employers": ["Example University"]}
    job = {"org": "Example University", "city": None, "region": None, "country": None,
           "title": "Professor", "department": None, "start": None, "end": None}  # fmt: skip
    world["registry"] = [
        hit(S.ORCID, "https://orcid.org/0000-0002-1825-0097", name, orcid="0000-0002-1825-0097",
            employment=[job], links=[listed])
    ]  # fmt: skip
    show = ["https://podcasts.apple.com/vn/podcast/talks/id5"]
    world["people"] = [
        _candidate("L\u00e2n Example", "co-founder of Example Tools", website=page, profiles=show)
    ]
    world["pages"][TEAM] = _team("L\u00e2n Example is co-founder of Example Tools.")
    people = finder.search("x")["people"]
    assert sorted(p["name"] for p in people) == sorted(["L\u00e2n Example", name])


@pytest.mark.parametrize("site", ["https://bigcorp.example.com", "https://www.example.com/"])
def test_an_employers_front_page_does_not_join_two_people(world: dict[str, Any], site: str) -> None:
    world["parsed"] |= {"employers": ["Big Corp"]}
    world["registry"] = [
        hit(S.ORCID, "https://orcid.org/0000-0002-1825-0097", "Minh Sample",
            orcid="0000-0002-1825-0097", links=[site])
    ]  # fmt: skip
    world["people"] = [_candidate("Minh Sample", "designer at Big Corp", website=site)]
    world["pages"][TEAM] = _team("Minh Sample is a designer at Big Corp.")
    assert len(finder.search("x")["people"]) == 2


def test_one_failing_side_does_not_lose_the_other(world: dict[str, Any]) -> None:
    world["parsed"] |= {"schools": ["Example University"]}
    world["people"] = ClaudeError("Claude took longer than 420 seconds.")
    r = finder.search("x")
    assert any("420" in n for n in r["notes"])


def test_two_searches_from_different_angles_become_one_list(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["more"] = [_candidate("Minh Sample", "designer at Example")]
    world["pages"][TEAM] = _team(
        "Lan Example is co-founder of Example Tools. Minh Sample is designer at Example."
    )
    assert {p["name"] for p in finder.search("x")["people"]} == {"Lan Example", "Minh Sample"}
    assert {kw["angle"] for _, _, kw in world["asked"]} == set(finder.ANGLES)


def test_one_person_found_twice_keeps_the_best_of_both(world: dict[str, Any]) -> None:
    talk = "https://events.example.net/talk"
    lan = "https://www.linkedin.com/in/lan-example"
    first = _candidate("Lan Example", "co-founder of Example Tools", profiles=[lan])
    second = _candidate(
        "Lan Example", "a page that is gone", "lives in Hanoi", url=talk, headline="Speaker",
        profiles=["https://vn.linkedin.com/in/lan-example/"], note="The talk is from 2021.",
    )  # fmt: skip
    world |= {"people": [first], "more": [second]}
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    world["pages"][talk] = Page(talk, "Talk", f"Lan Example lives in Hanoi. {FILLER}", "")
    (p,) = finder.search("x")["people"]
    assert [t["check"] for t in p["traits"]] == ["checked", "checked"]
    assert (p["headline"], p["note"]) == ("Founder, Example Tools", "The talk is from 2021.")


def test_two_people_with_one_name_are_not_joined(world: dict[str, Any]) -> None:
    other = "https://events.example.net/talk"
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["more"] = [_candidate("Lan Example", "a nurse in Danang", url=other)]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    world["pages"][other] = Page(other, "Talk", f"Lan Example is a nurse in Danang. {FILLER}", "")
    assert len(finder.search("x")["people"]) == 2


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"website": "https://lan.example.org"}, {"website": "https://other.example"}),
        (
            {"profiles": ["https://www.linkedin.com/in/lan-1"]},
            {"profiles": ["https://www.linkedin.com/in/lan-2"]},
        ),
    ],
)
def test_a_shared_page_does_not_join_people_with_different_accounts(
    world: dict[str, Any], first: dict[str, Any], second: dict[str, Any]
) -> None:
    quote = "co-founder of Example Tools"
    world["people"] = [_candidate("Lan Example", quote, **first)]
    world["more"] = [_candidate("Lan Example", quote, **second)]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    assert len(finder.search("x")["people"]) == 2


def test_one_failed_search_is_said_and_the_other_is_kept(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["more"] = ClaudeError("Claude took longer than 420 seconds.")
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    r = finder.search("x")
    assert [p["name"] for p in r["people"]] == ["Lan Example"]
    assert len(r["notes"]) == 1 and "may be missing" in r["notes"][0] and "420" in r["notes"][0]


@pytest.mark.parametrize(
    "page",
    [
        "https://podcasts.apple.com/us/podcast/talks/id5?i=%d",
        "https://podcasts.apple.com/us/podcast/talks-%d/id5",
        "https://www.facebook.com/permalink.php?story_fbid=%d&id=9",
    ],
)
def test_two_episodes_of_one_show_do_not_join_two_people(world: dict[str, Any], page: str) -> None:
    one, two = page % 1, page % 2
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools", url=one)]
    world["more"] = [_candidate("Lan Example", "teaches yoga in Hanoi", url=two, organization="")]
    world["pages"] = {
        one: Page(one, "One", f"Lan Example is co-founder of Example Tools. {FILLER}", ""),
        two: Page(two, "Two", f"Lan Example teaches yoga in Hanoi. {FILLER}", ""),
    }
    assert len(finder.search("x")["people"]) == 2


@pytest.mark.parametrize("error", [KeyError("people"), OSError("no more processes")])
def test_an_unexpected_failure_in_one_search_keeps_the_other(
    world: dict[str, Any], error: Exception
) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["more"] = error
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    r = finder.search("x")
    assert [p["name"] for p in r["people"]] == ["Lan Example"]
    assert "may be missing" in r["notes"][0] and type(error).__name__ in r["notes"][0]


def test_a_registry_failure_keeps_the_web_results(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any, **__: Any) -> PeopleResult:
        raise KeyError("affiliation")

    monkeypatch.setattr(finder, "find_people", broken)
    world["parsed"] |= {"employers": ["Example Tools"]}
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    r = finder.search("x")
    assert [p["name"] for p in r["people"]] == ["Lan Example"]
    assert any("registries" in n for n in r["notes"])


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Nguyễn Văn Hùng", "Nguyễn Văn Hưng"),
        ("Nguyễn Anh", "Nguyễn Tuấn Anh"),
    ],
)
def test_similar_names_on_one_page_stay_two_people(
    world: dict[str, Any], first: str, second: str
) -> None:
    world["people"] = [_candidate(first, "co-founder of Example Tools")]
    world["more"] = [_candidate(second, "co-founder of Example Tools")]
    world["pages"][TEAM] = _team(
        f"{first} is co-founder of Example Tools. {second} is co-founder of Example Tools."
    )
    assert {p["name"] for p in finder.search("x")["people"]} == {first, second}


LINKEDIN = "https://www.linkedin.com/in/"


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Nguyen Van Hung", "Nguyễn Văn Hùng"),
        ("Lan Nguyen", "Nguyễn Lan"),
        ("L. Example", "Lan Example"),
    ],
)
def test_one_linkedin_profile_joins_two_spellings(
    world: dict[str, Any], first: str, second: str
) -> None:
    quote, lan = "co-founder of Example Tools", [LINKEDIN + "lan-99"]
    world["people"] = [_candidate(first, quote, profiles=lan, website="https://lan.example.org")]
    world["more"] = [
        _candidate(second, quote, profiles=lan, website="https://lan.example.org/about")
    ]
    world["pages"][TEAM] = _team(f"{second} is co-founder of Example Tools.")
    assert len(finder.search("x")["people"]) == 1


def test_a_shared_page_with_another_spelling_is_shown_twice_and_said(
    world: dict[str, Any],
) -> None:
    # The page may also name Nguyễn Văn Hưng, and the plain spelling fits both.
    quote = "co-founder of Example Tools"
    world["people"] = [_candidate("Nguyen Van Hung", quote, note="Old page.")]
    world["more"] = [_candidate("Nguyễn Văn Hùng", quote)]
    world["pages"][TEAM] = _team("Nguyễn Văn Hùng is co-founder of Example Tools.")
    notes = {p["name"]: p["note"] for p in finder.search("x")["people"]}
    assert notes == {
        "Nguyen Van Hung": "Old page. May be the same person as Nguyễn Văn Hùng in this list.",
        "Nguyễn Văn Hùng": "May be the same person as Nguyen Van Hung in this list.",
    }


@pytest.mark.parametrize(
    "shared",
    ["https://www.facebook.com/exampletools", "https://www.youtube.com/@exampleshow"],
)
def test_a_shared_company_account_does_not_join_similar_names(
    world: dict[str, Any], shared: str
) -> None:
    world["people"] = [_candidate("Nguyễn Anh", "co-founder of Example Tools", profiles=[shared])]
    world["more"] = [_candidate("Nguyễn Tuấn Anh", "designer of Example Tools", profiles=[shared])]
    world["pages"][TEAM] = _team(
        "Nguyễn Anh is co-founder of Example Tools. Nguyễn Tuấn Anh is designer of Example Tools."
    )
    people = finder.search("x")["people"]
    assert {(p["name"], p["note"]) for p in people} == {("Nguyễn Anh", ""), ("Nguyễn Tuấn Anh", "")}


def test_a_colleagues_linkedin_that_both_cite_does_not_join_them(world: dict[str, Any]) -> None:
    founder = LINKEDIN + "nguyen-anh-example"
    world["people"] = [_candidate("Nguyễn Anh", "co-founder of Example Tools", url=founder)]
    world["more"] = [_candidate("Nguyễn Tuấn Anh", "works with the founder", url=founder)]
    names = {p["name"] for p in finder.search("x")["people"]}
    assert names == {"Nguyễn Anh", "Nguyễn Tuấn Anh"}


def test_one_community_account_does_not_join_people_with_different_employers(
    world: dict[str, Any],
) -> None:
    group, quote = ["https://www.facebook.com/examplecommunity"], "speaker at Example Day"
    world["people"] = [_candidate("Minh Sample", quote, profiles=group)]
    world["more"] = [
        _candidate("Minh Sample", quote, profiles=group, organization="Sample Hospital")
    ]
    world["pages"][TEAM] = _team("Minh Sample is a speaker at Example Day.")
    people = finder.search("x")["people"]
    assert [p["note"] for p in people] == [
        "May be the same person as Minh Sample in this list."
    ] * 2


@pytest.mark.parametrize("own", [
    {"website": "https://lanexample.org"}, {"profiles": ["https://x.com/lan.example"]},
    {"website": "https://lanexample.github.io"}, {"website": "https://medium.com/@lanexample"},
])  # fmt: skip
def test_an_address_made_of_their_name_joins_two_ways_to_write_an_employer(
    world: dict[str, Any], own: dict[str, Any]
) -> None:
    quote = "co-founder of Example Tools"
    world["people"] = [_candidate("Lan Example", quote, organization="NUS", **own)]
    world["more"] = [
        _candidate("Lan Example", quote, organization="National University of Singapore", **own)
    ]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    assert len(finder.search("x")["people"]) == 1


def test_their_linkedin_joins_them_also_when_one_search_only_cites_it(
    world: dict[str, Any],
) -> None:
    quote, mine = "co-founder of Example Tools", LINKEDIN + "lan-example"
    world["people"] = [_candidate("Lan Example", quote, organization="NUS", profiles=[mine])]
    other = _candidate("Lan Example", quote, organization="National University of Singapore")
    other["traits"].append({"trait": 2, "status": "met", "quote": "Hanoi", "source_url": mine})
    world["more"] = [other]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    assert len(finder.search("x")["people"]) == 1


@pytest.mark.parametrize(
    ("first", "second", "people"),
    [("X", "X", 1), ("\u6771\u4eac\u5927\u5b66", "\u6771\u4eac\u5927\u5b66", 1),
     ("\u6771\u4eac\u5927\u5b66", "\u4eac\u90fd\u5927\u5b66", 2)],
)  # fmt: skip
def test_employers_without_plain_words_are_compared_as_written(
    world: dict[str, Any], first: str, second: str, people: int
) -> None:
    quote = "co-founder of Example Tools"
    world["people"] = [_candidate("Lan Example", quote, organization=first)]
    world["more"] = [_candidate("Lan Example", quote, organization=second)]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    assert len(finder.search("x")["people"]) == people


def test_every_spelling_is_known_when_accounts_are_looked_up(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []

    def collect(name: str, *_: Any, **kw: Any) -> list[Link]:
        asked.append((name, kw["spellings"]))
        return []

    monkeypatch.setattr(finder, "collect_links", collect)
    finder._links({"name": "Lan Nguyen Thi", "spellings": ["Nguyen Lan"], "website": "",
                   "profiles": [], "listed": {}, "linked": {}})  # fmt: skip
    both = ("Lan Nguyen Thi", "Nguyen Lan")
    assert asked == [("Lan Nguyen Thi", both), ("Nguyen Lan", both)]


def test_linkedin_profiles_that_are_only_cited_tell_people_apart(world: dict[str, Any]) -> None:
    quote = "co-founder of Example Tools"
    first, second = _candidate("Minh Sample", quote), _candidate("Minh Sample", quote)
    for person, handle in ((first, "minh-1"), (second, "minh-2")):
        person["traits"].append(
            {"trait": 2, "status": "met", "quote": "Hanoi", "source_url": LINKEDIN + handle}
        )
    world |= {"people": [first], "more": [second]}
    world["pages"][TEAM] = _team("Minh Sample is co-founder of Example Tools.")
    people = finder.search("x")["people"]
    assert [p["note"] for p in people] == ["", ""]


def test_accounts_are_looked_up_under_every_spelling(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = Link("x", "https://x.com/nlan", "nlan", "own", "https://lan.example.org")

    def collect(name: str, *_: Any, **__: Any) -> list[Link]:
        weak = Link("x", "https://x.com/nlan", "nlan", "search")
        return [mine] if name == "Nguyen Lan" else [weak]

    monkeypatch.setattr(finder, "collect_links", collect)
    quote, lan = "co-founder of Example Tools", [LINKEDIN + "lan-99"]
    world["people"] = [_candidate("Nguyen Lan", quote, profiles=lan)]
    world["more"] = [_candidate("Nguyen Thi Lan", quote, profiles=lan)]
    world["pages"][TEAM] = _team("Nguyen Lan is co-founder of Example Tools.")
    (p,) = finder.search("x")["people"]
    assert [(x["handle"], x["basis"]) for x in p["links"]] == [("nlan", "own")]
    monkeypatch.setattr(finder, "web_content", lambda *_, **__: {"items": [], "website": "",
                                                           "profiles": []})  # fmt: skip
    monkeypatch.setattr(finder, "_identified", lambda _: ([], []))
    monkeypatch.setattr(finder, "_by_name", lambda _: ([], []))
    assert [x["basis"] for x in finder.profile(p)["links"]] == ["own"]


@pytest.mark.parametrize("over", [{"organization": "Sample Hospital"}, {"organization": ""}])
@pytest.mark.parametrize("swapped", [False, True])
def test_two_namesakes_on_one_page_never_swap_evidence(
    world: dict[str, Any], over: dict[str, Any], swapped: bool
) -> None:
    pair = [
        _candidate("Minh Sample", "co-founder of Example Tools"),
        _candidate("Minh Sample", "a nurse at Sample Hospital", organization="Sample Hospital"),
    ]
    again = [_candidate("Minh Sample", "a nurse at Sample Hospital", **over)]
    world |= {"people": again, "more": pair} if swapped else {"people": pair, "more": again}
    world["pages"][TEAM] = _team(
        "Minh Sample is co-founder of Example Tools. Minh Sample is a nurse at Sample Hospital."
    )
    founders = [
        p for p in finder.search("x")["people"]
        if "founder" in p["traits"][0]["evidence"] and p["organization"] == "Example Tools"
    ]  # fmt: skip
    # An unclear case may show the nurse twice, but the founder is always there and only once.
    assert len(founders) == 1


def test_different_accounts_on_any_network_keep_people_apart(world: dict[str, Any]) -> None:
    quote = "co-founder of Example Tools"
    facebook = "https://www.facebook.com/"
    world["people"] = [_candidate("Lan Example", quote, profiles=[facebook + "lan.one"])]
    world["more"] = [_candidate("Lan Example", quote, profiles=[facebook + "lan.two"])]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    assert len(finder.search("x")["people"]) == 2


@pytest.mark.parametrize(
    ("first", "second"), [("L. Example", "Lan Example"), ("Nguyen Lan", "Nguyen Thi Lan")]
)
def test_joining_two_spellings_keeps_what_each_page_confirms(
    world: dict[str, Any], first: str, second: str
) -> None:
    talk, lan = "https://events.example.net/talk", ["https://www.linkedin.com/in/lan-example"]
    world["people"] = [_candidate(first, "a page that is gone", profiles=lan)]
    world["more"] = [
        _candidate(second, "co-founder of Example Tools", "lives in Hanoi", url=talk, profiles=lan)
    ]
    text = f"{second} is co-founder of Example Tools. {second} lives in Hanoi. {FILLER}"
    world["pages"][talk] = Page(talk, "Talk", text, "")
    (p,) = finder.search("x")["people"]
    assert (p["name"], p["confirmed"]) == (second, 2)


@pytest.mark.parametrize("status", ["mismatch", "partial"])
@pytest.mark.parametrize("swapped", [False, True])
def test_pages_that_differ_are_both_mentioned(
    world: dict[str, Any], swapped: bool, status: str
) -> None:
    talk, lan = "https://events.example.net/talk", ["https://www.linkedin.com/in/lan-example"]
    no = _candidate("Lan Example", "based in Singapore since 2019", profiles=lan)
    no["traits"][0] |= {"trait": 2, "status": status}
    yes = _candidate("Lan Example", "based in Hanoi since 2026", url=talk, profiles=lan)
    yes["traits"][0]["trait"] = 2
    world |= {"people": [yes], "more": [no]} if swapped else {"people": [no], "more": [yes]}
    world["pages"][TEAM] = _team("Lan Example is based in Singapore since 2019.")
    text = f"Lan Example is based in Hanoi since 2026. {FILLER}"
    world["pages"][talk] = Page(talk, "Talk", text, "")
    (p,) = finder.search("x")["people"]
    shown, other = ("Hanoi", "Singapore") if swapped else ("Singapore", "Hanoi")
    assert shown in p["traits"][1]["evidence"]
    assert "another page says" in p["note"] and other in p["note"]


def test_people_beyond_the_limit_are_counted(world: dict[str, Any]) -> None:
    names = [f"Lan Example{chr(97 + i) * 3}" for i in range(17)]
    world["people"] = [_candidate(n, "co-founder of Example Tools") for n in names]
    world["pages"][TEAM] = _team(" ".join(f"{n} is co-founder of Example Tools." for n in names))
    r = finder.search("x")
    assert len(r["people"]) == finder.MAX_PEOPLE
    assert any(n.startswith("2 more people") for n in r["notes"])


def test_accounts_on_a_cited_profile_page_are_collected(world: dict[str, Any]) -> None:
    url = "https://mentors.example.net/lan-example"
    html = '<a href="https://www.linkedin.com/in/lx-99">In</a><a href="https://x.com/mentors">X</a>'
    world["people"] = [_candidate("Lan Example", "mentor in Hanoi", url=url)]
    world["pages"][url] = Page(url, "Lan Example | Mentors", f"mentor in Hanoi {FILLER}", html)
    (p,) = finder.search("x")["people"]
    assert p["linked"] == {"https://www.linkedin.com/in/lx-99": url}


def test_accounts_on_a_page_about_several_people_are_not_collected(world: dict[str, Any]) -> None:
    html = '<a href="https://www.linkedin.com/in/lx-99">In</a>'
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    text = f"Lan Example is co-founder of Example Tools. {FILLER}"
    world["pages"][TEAM] = Page(TEAM, "Team", text, html)
    assert finder.search("x")["people"][0]["linked"] == {}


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
    news, own = "https://news.example/arrest", "https://blog.lan.example.org/post"
    monkeypatch.setattr(
        finder,
        "web_content",
        lambda *_, **__: {
            "website": "",
            "profiles": ["https://www.linkedin.com/in/lan-example"],
            "items": [
                {"kind": "talk", "title": "Shipping tools", "url": talk, "date": "2026-05"},
                {"kind": "talk", "title": "Shoes", "url": other, "date": ""},
                {"kind": "news", "title": "Arrest", "url": news, "date": ""},
                {"kind": "article", "title": "Call 0900 000 000", "url": own, "date": ""},
                {"kind": "talk", "title": "Bad", "url": "javascript:alert(1)", "date": ""},
            ],
        },
    )
    outcomes = [
        SourceOutcome(S.ITUNES, [], "error", "HTTP 503"),
        SourceOutcome(S.YOUTUBE, [], "missing_key", "set YOUTUBE_API_KEY"),
    ]
    monkeypatch.setattr(finder, "run_sources", lambda *_: outcomes)
    monkeypatch.setattr(
        finder,
        "collect_links",
        lambda name, site, urls, **_: [Link("linkedin", u, "l") for u in urls],
    )
    world["pages"] = {
        talk: Page(talk, "Talk", f"Lan Example of Example Tools on shipping. {FILLER}", ""),
        news: Page(news, "News", f"Police arrested Lan Example on Monday. {FILLER}", ""),
        own: Page(own, "Post", f"Lan Example. {FILLER}", ""),
        other: Page(other, "Shoes", FILLER, ""),
    }
    r = finder.profile(
        {
            "name": "Lan Example",
            "headline": "Founder, Example Tools",
            "organization": "Example Tools",
            "website": "https://lan.example.org",
        }
    )
    assert {i["title"]: i["check"] for i in r["items"]} == {
        "Shipping tools": "checked",
        "Arrest": "open",
        "Call": "checked",
    }
    assert r["links"][0]["platform"] == "linkedin"
    assert r["notes"] == [
        "No answer from Apple Podcasts, so some results may be missing.",
        "Only the web search covers these, no key set: YouTube.",
    ]


def test_content_under_a_nickname_is_kept_to_check(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = "https://show.example/1"
    item = {"kind": "podcast", "title": "Episode 1", "url": url, "date": ""}
    monkeypatch.setattr(
        finder, "web_content", lambda *_, **__: {"website": "", "profiles": [], "items": [item]}
    )
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    world["pages"] = {url: Page(url, "Show", f"Our guest runi. {FILLER}", "")}
    assert finder.profile({"name": "Lan Example"})["items"] == []
    (kept,) = finder.profile({"name": "Lan Example", "aliases": ["runi"]})["items"]
    assert kept["check"] == "open"


@pytest.mark.parametrize("basis, title, check", [
    ("own", "Shipping", "record"), ("search", "Found by search", "open"),
])  # fmt: skip
def test_the_latest_videos_come_from_their_channel(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, basis: Any, title: str, check: str
) -> None:
    channel, talk = "https://www.youtube.com/@lanexample", "https://www.youtube.com/watch?v=talk"
    other = "https://www.youtube.com/watch?v=other"
    item = {"kind": "video", "title": "Found by search", "url": talk, "date": "2026-05-02"}
    monkeypatch.setattr(
        finder, "web_content", lambda *_, **__: {"website": "", "profiles": [], "items": [item]}
    )
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    found = [Link("youtube", channel, "lanexample", basis)]
    monkeypatch.setattr(finder, "collect_links", lambda *_, **__: found)
    day = {"published": "2026-05-02T10:00:00+00:00"}
    hits = [make_hit(S.YOUTUBE, "video", u, "Shipping", "", dict(day), "") for u in (talk, other)]
    monkeypatch.setattr(finder, "channel_videos", lambda _: hits)
    r = finder.profile({"name": "Lan Example"})
    assert [(i["title"], i["date"], i["check"]) for i in r["items"]] == [
        (title, "2026-05-02", check), ("Shipping", "2026-05-02", check),
    ]  # fmt: skip


@pytest.mark.parametrize("error", [SourceError("youtube", "HTTP 404"), LookupError("encoding")])
def test_a_channel_that_does_not_answer_is_mentioned(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def gone(_: str) -> list[Hit]:
        raise error

    nothing = {"website": "", "profiles": [], "items": []}
    monkeypatch.setattr(finder, "web_content", lambda *_, **__: nothing)
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    found = [Link("youtube", "https://www.youtube.com/@gone", "gone", "search")]
    monkeypatch.setattr(finder, "collect_links", lambda *_, **__: found)
    monkeypatch.setattr(finder, "channel_videos", gone)
    assert finder.profile({"name": "Lan Example"})["notes"] == [
        "No answer from YouTube, so some results may be missing."
    ]


def test_a_missing_openalex_record_is_mentioned(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    nothing = {"website": "", "profiles": [], "items": []}
    monkeypatch.setattr(finder, "web_content", lambda *_, **__: nothing)
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    monkeypatch.setattr(SOURCES[S.OPENALEX], "fetch", lambda _: None)
    person = {"name": "Lan Example", "identifiers": {"orcid": "0000-0002-1825-0097"}}
    assert any("OpenAlex" in n for n in finder.profile(person)["notes"])


def test_one_person_who_cannot_be_checked_does_not_lose_the_others(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:

    def check(name: str, *args: Any) -> Any:
        if name == "Minh Sample":
            raise ValueError("odd page")
        return check_evidence(name, *args)

    monkeypatch.setattr(finder, "check_evidence", check)
    world["people"] = [
        _candidate("Minh Sample", "co-founder of Example Tools"),
        _candidate("Lan Example", "co-founder of Example Tools"),
    ]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    r = finder.search("founders")
    assert [p["name"] for p in r["people"]] == ["Lan Example"]
    assert "1 person could not be checked and is missing here." in r["notes"]


DENIED = "Lan Example is not a co-founder of Example Tools."


def _excerpt(text: str) -> str:
    return excerpt("Lan Example", "co-founder of Example Tools", _team(text))


def test_words_that_do_not_prove_the_trait_are_not_confirmed(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools", "in Vietnam")]
    world["pages"][TEAM] = _team(DENIED)
    world["refused"] = (_excerpt(DENIED),)
    (p,) = finder.search("founders")["people"]
    assert [t["check"] for t in p["traits"]] == ["page", "open"]
    assert (p["confirmed"], p["to_check"]) == (0, 2)
    # Only what the page rules let through is asked about: this check never raises a claim.
    (claim,) = world["claims"]
    assert claim["name"] == "Lan Example" and claim["trait"] == PARSED["traits"][0]
    assert claim["quote"] == "co-founder of Example Tools"


def test_a_better_page_for_the_same_trait_is_kept(world: dict[str, Any]) -> None:
    other = "https://news.example/lan"
    quote = "co-founder of Example Tools"
    candidate = _candidate("Lan Example", quote)
    candidate["traits"].append(candidate["traits"][0] | {"source_url": other})
    world["people"] = [candidate]
    world["pages"][TEAM] = _team(DENIED)
    world["pages"][other] = Page(other, "News", f"Lan Example, {quote}. {FILLER}", "")
    world["refused"] = (_excerpt(DENIED),)
    (p,) = finder.search("founders")["people"]
    assert (p["traits"][0]["check"], p["traits"][0]["source_url"]) == ("checked", other)


def test_nothing_is_confirmed_when_the_second_check_fails(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    world["refused"] = ClaudeError("Claude took longer than 90 seconds.")
    r = finder.search("founders")
    assert r["people"][0]["traits"][0]["check"] == "page"
    assert any("second check" in n and "90 seconds" in n for n in r["notes"])


def test_no_second_check_without_a_claim_to_check(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Lan Example", "in Vietnam")]
    world["pages"][TEAM] = _team("Lan Example is a designer.")
    world["refused"] = ClaudeError("must not be asked")
    assert finder.search("founders")["notes"] == []


@pytest.mark.parametrize("status", ["partial", "mismatch"])
def test_a_claim_that_never_counts_as_confirmed_is_left_alone(
    world: dict[str, Any], status: str
) -> None:
    candidate = _candidate("Lan Example", "co-founder of Example Tools")
    candidate["traits"][0]["status"] = status
    world["people"] = [candidate]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools.")
    (p,) = finder.search("founders")["people"]
    assert world["claims"] == [] and p["traits"][0]["check"] == "checked"


EMAIL = "lan.example@example.edu"
FACULTY = "https://example.edu/people/lan-example"


def _faculty() -> Page:
    text = f"Lan Example\nPhD in psychology, Example University\nEmail: {EMAIL}\n{FILLER}"
    return Page(FACULTY, "Lan Example", text, "")


def test_a_work_email_on_a_cited_page_about_them_comes_with_its_page(
    world: dict[str, Any],
) -> None:
    quote = "PhD in psychology, Example University"
    world["people"] = [_candidate("Lan Example", quote, url=FACULTY)]
    world["pages"][FACULTY] = _faculty()
    (p,) = finder.search("psychologists")["people"]
    assert p["work_email"] == {"address": EMAIL, "page": FACULTY}
    assert EMAIL not in str({k: v for k, v in p.items() if k != "work_email"})
    assert EMAIL not in str(world["claims"])  # not needed to judge a trait, so not sent along


def test_no_work_email_when_no_page_offers_one(world: dict[str, Any]) -> None:
    world["people"] = [_candidate("Lan Example", "co-founder of Example Tools")]
    world["pages"][TEAM] = _team("Lan Example is co-founder of Example Tools. Email: hi@x.example")
    (p,) = finder.search("founders")["people"]
    assert p["work_email"] is None


def test_a_profile_looks_for_a_work_email_on_their_own_site(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    site = "https://lanexample.dev"
    nothing = {"items": [], "website": "", "profiles": []}
    monkeypatch.setattr(finder, "web_content", lambda *_, **__: nothing)
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    world["pages"][site] = Page(site, "Lan Example", "Lan Example\nEmail: hi@lanexample.dev", "")
    r = finder.profile({"name": "Lan Example", "website": site})
    assert r["work_email"] == {"address": "hi@lanexample.dev", "page": site}
    assert finder.profile({"name": "Minh Sample", "website": ""})["work_email"] is None


def test_a_profile_keeps_the_work_email_the_search_found(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    nothing = {"items": [], "website": "", "profiles": []}
    monkeypatch.setattr(finder, "web_content", lambda *_, **__: nothing)
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    known = {"address": EMAIL, "page": FACULTY}
    assert finder.profile({"name": "Lan Example", "work_email": known})["work_email"] == known


def test_a_profile_looks_for_a_work_email_on_their_page_at_work(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    found = {"items": [], "website": "", "profiles": [], "work_page": FACULTY}
    monkeypatch.setattr(finder, "web_content", lambda *_, **__: found)
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    world["pages"][FACULTY] = _faculty()
    r = finder.profile({"name": "Lan Example"})
    assert r["work_email"] == {"address": EMAIL, "page": FACULTY}
    assert r["website"] == ""  # their employer's page is not their own site
    assert r["work_page"] == FACULTY


def test_a_page_at_work_that_cannot_be_read_is_given_to_open(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    found = {"items": [], "website": "", "profiles": [], "work_page": FACULTY}
    monkeypatch.setattr(finder, "web_content", lambda *_, **__: found)
    monkeypatch.setattr(finder, "run_sources", lambda *_: [])
    world["pages"][FACULTY] = None
    r = finder.profile({"name": "Lan Example"})
    assert (r["work_email"], r["work_page"]) == (None, FACULTY)
    title = "Lan T. Example"
    world["pages"][FACULTY] = Page(FACULTY, title, f"{title} studies memory. {FILLER}", "")
    assert finder.profile({"name": "Lan Example"})["work_page"] == FACULTY
    world["pages"][FACULTY] = Page(FACULTY, "Minh Sample", f"Minh Sample. {FILLER}", "")
    assert finder.profile({"name": "Lan Example"})["work_page"] == ""  # it is about someone else
