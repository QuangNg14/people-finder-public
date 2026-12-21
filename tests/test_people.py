from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx

from core.__main__ import main
from core.models import Entity, Hit
from core.models import SourceName as S
from core.people import (
    MAX_REGISTRY_QUERIES,
    Criteria,
    Match,
    find_people,
    judge,
    plan_registry,
    web_queries,
)
from core.sources.orcid import solr_phrase
from tests.conftest import load
from tests.helpers import hit

URL = "https://orcid.org/0000-0000-0000-0001"
EXAMPLE = Criteria(
    schools=("Rice University",),
    degree="phd",
    fields=("psychology",),
    employers=("Acme Labs",),
    locations=("New York",),
    backgrounds=("Vietnamese", "Vietnam"),
)


def _job(org: str, title: str = "", end: int | None = None, **place: Any) -> dict[str, Any]:
    base = {"org": org, "title": title, "department": None, "start": 2001, "end": end}
    return {**base, "city": None, "region": None, "country": None, **place}


def _verdict(c: Criteria, name: str = "Pat Doe", **payload: Any) -> dict[str, Match]:
    h: Hit = hit(S.ORCID, URL, name, **payload)
    return {m.criterion: m for m in judge(Entity(name, {}, 1, 0.5, [h]), c).matches}


def _mock_orcid(router: respx.Router, ids: list[str]) -> respx.Route:
    result = [{"orcid-identifier": {"path": i}} for i in ids]
    router.get(url__regex=r".*/record$").mock(
        return_value=httpx.Response(200, json=load("orcid_record.json"))
    )
    return router.get("https://pub.orcid.org/v3.0/search/").mock(
        return_value=httpx.Response(200, json={"num-found": len(ids), "result": result})
    )


def test_example_question_finds_a_person_with_every_criterion_cited() -> None:
    with respx.mock(assert_all_called=False) as router:
        _mock_orcid(router, ["0000-0000-0000-0001"])
        router.route(host="api.openalex.org").mock(return_value=httpx.Response(503))
        r = find_people(EXAMPLE)
    assert [p.entity.display_name for p in r.people] == ["Mai Example"]
    person = r.people[0]
    assert person.met == 5, person.matches
    assert all(m.source_url == URL for m in person.matches)
    assert any(s.source is S.EXA and "missing_key" in s.note for s in r.steps)
    assert any(s.source is S.OPENALEX and "503" in s.note for s in r.steps)
    assert "private@example.org" not in repr(r)


def test_a_vietnamese_name_is_never_evidence() -> None:
    c = Criteria(backgrounds=("Vietnamese", "Vietnam"))
    assert _verdict(c, name="Nguyen Thi Mai", bio="I study teams.")["background"].status == (
        "unknown"
    )


@pytest.mark.parametrize(
    ("bio", "status"),
    [
        ("I am a Vietnamese researcher", "met"),
        ("Born and raised in Hue, Vietnam", "met"),
        ("Vietnamese American scholar", "met"),
        ("I am Vietnamese and live in Queens", "met"),
        ("Studies Vietnamese verb tones", "partial"),
        ("I am interested in Vietnam", "partial"),
        ("I am a historian of Vietnam", "partial"),
        ("I am a Vietnamese literature professor", "partial"),
        ("I am interested in how teams across Asia trade with Vietnam", "partial"),
        ("Studies teams", "unknown"),
    ],
)
def test_background_needs_self_description(bio: str, status: str) -> None:
    assert _verdict(Criteria(backgrounds=("Vietnamese", "Vietnam")), bio=bio)[
        "background"
    ].status == (status)


def test_schooling_in_the_country_is_only_partial() -> None:
    c = Criteria(backgrounds=("Vietnam",))
    m = _verdict(c, education=[_job("Hue University", "BA", 2005, country="VN")])["background"]
    assert m.status == "partial" and m.evidence.startswith("Studied there")


def test_working_at_a_school_is_not_attending_it() -> None:
    c = Criteria(schools=("Rice University",))
    assert _verdict(c, employment=[_job("Rice University", "Postdoc")])["school"].status == (
        "partial"
    )
    assert _verdict(c, education=[_job("Rice University", "BA", 2005)])["school"].status == "met"


@pytest.mark.parametrize(
    ("title", "end", "status"),
    [
        ("PhD, Psychology", 2010, "met"),
        ("Ph.D. in Psychological Sciences", 2010, "met"),
        ("Doctor of Philosophy, Psychology", None, "met"),
        ("BA Psychology", 2010, "partial"),
        ("Postdoctoral training, Psychology", 2010, "partial"),
        ("PhD student, Psychology", None, "partial"),
        ("PhD, Chemistry", 2010, "unknown"),
    ],
)
def test_degree_and_field_must_be_the_same_degree(title: str, end: int | None, status: str) -> None:
    c = Criteria(degree="phd", fields=("psychology",))
    assert _verdict(c, education=[_job("X University", title, end)])["degree"].status == status


def test_employer_current_past_and_elsewhere() -> None:
    c = Criteria(employers=("Google",))
    now = _job("Google (United States)")
    assert _verdict(c, employment=[now])["employer"].status == "met"
    past = _verdict(c, employment=[_job("Google", end=2015), _job("Acme")])["employer"]
    assert past.status == "partial" and past.evidence.startswith("In the past")
    assert _verdict(c, employment=[_job("Acme")])["employer"].status == "mismatch"
    assert _verdict(c)["employer"].status == "unknown"


@pytest.mark.parametrize(
    ("place", "want", "status"),
    [
        ({"city": "New York", "region": "NY"}, "New York", "met"),
        ({"city": "Albany", "region": "NY"}, "New York", "partial"),
        ({"city": "Austin", "region": "TX"}, "Texas", "met"),
        ({"city": "York", "region": "ME"}, "New York", "mismatch"),
    ],
)
def test_location(place: dict[str, Any], want: str, status: str) -> None:
    c = Criteria(locations=(want,))
    assert _verdict(c, employment=[_job("Acme", **place)])["location"].status == status


def test_an_undated_job_is_not_current_once_a_newer_entry_is_elsewhere() -> None:
    c = Criteria(employers=("Acme",), locations=("New York",))
    old = _job("Acme", city="New York", region="NY", start=2013)
    school = _job("Quinnipiac University", "MD", city="North Haven", region="CT", start=2015)
    moved = _verdict(c, employment=[old], education=[school])
    for name in ("employer", "location"):
        assert moved[name].status == "partial", moved[name]
        assert moved[name].evidence.startswith("May be out of date"), moved[name]

    second_job = _job("Beta", city="New York", region="NY", start=2015)
    assert _verdict(c, employment=[old, second_job])["employer"].status == "met"
    finished = {**school, "end": 2019}  # a visit that ended says nothing about the older job
    assert _verdict(c, employment=[old], education=[finished])["location"].status == "met"


def test_plan_starts_with_everything_then_relaxes() -> None:
    levels = plan_registry(EXAMPLE)
    assert len(levels[0]) == 1 and levels[0][0].count(" AND ") == 4
    assert len(levels[1]) == 5
    assert sum(len(level) for level in levels) <= MAX_REGISTRY_QUERIES
    assert plan_registry(Criteria(degree="phd")) == []  # a level alone would match everyone


def test_profile_searches_never_name_a_background() -> None:
    queries = web_queries(EXAMPLE)
    assert len(queries) == 3 and not any("vietnam" in q.lower() for q in queries)
    assert web_queries(Criteria(backgrounds=("Vietnamese",))) == []


def test_user_values_cannot_add_query_operators() -> None:
    assert solr_phrase('Rice" OR text:"x') == '"Rice OR text: x"'


def test_criteria_need_something_and_a_known_degree() -> None:
    with pytest.raises(ValueError, match="at least one"):
        Criteria(schools=(" ",))
    with pytest.raises(ValueError, match="degree must be"):
        Criteria(degree="wizard")  # type: ignore[arg-type]


def test_a_verdict_without_a_source_cannot_exist() -> None:
    with pytest.raises(ValueError, match="source_url"):
        Match("school", "met", "trust me")


def test_people_cut_by_the_limit_are_counted() -> None:
    with respx.mock(assert_all_called=False) as router:
        _mock_orcid(router, ["0000-0000-0000-0001", "0000-0000-0000-0002"])
        r = find_people(Criteria(schools=("Rice University",), degree="phd"), limit=1)
    assert len(r.people) == 1 and r.not_shown == 1


def test_brief_output_keeps_links_and_coverage(capsys: pytest.CaptureFixture[str]) -> None:
    with respx.mock(assert_all_called=False) as router:
        _mock_orcid(router, ["0000-0000-0000-0001"])
        assert main(["people", "--school", "Rice University", "--degree", "phd", "--brief"]) == 0
    out = capsys.readouterr().out
    assert "1 meet every criterion" in out and URL in out and "school: met" in out
    assert "exa |" in out and "missing_key" in out


def test_registry_outage_is_reported_not_hidden() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(500))
        r = find_people(EXAMPLE)
    assert r.people == []
    assert any(s.source is S.ORCID and s.found is None and s.note for s in r.steps)
