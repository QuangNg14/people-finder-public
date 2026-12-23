"""Wrong claims about people found in the review of criteria search. Every name here is invented."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx

from core.api import find_people_json, people_brief
from core.models import Entity, Hit
from core.models import SourceName as S
from core.people import MAX_FAILED_RECORDS, Criteria, Match, find_people, judge
from core.resolve import fold, names_match, orgs_overlap, resolve_identity
from core.sources.orcid import Orcid
from tests.conftest import load
from tests.helpers import hit

URL = "https://orcid.org/0000-0000-0000-0001"
OPENALEX_URL = "https://openalex.org/A1"
SEARCH = "https://pub.orcid.org/v3.0/search/"
VIETNAM = Criteria(backgrounds=("Vietnamese", "Vietnam"))


def _entry(org: str, title: str = "", start: int | None = 2001, end: int | None = None,
           **place: Any) -> dict[str, Any]:  # fmt: skip
    return {"org": org, "title": title, "start": start, "end": end, **place}


def _judge(c: Criteria, *hits: Hit) -> dict[str, Match]:
    return {m.criterion: m for m in judge(Entity("Pat Doe", {}, 1, 0.5, list(hits)), c).matches}


def _verdict(c: Criteria, **payload: Any) -> dict[str, Match]:
    return _judge(c, hit(S.ORCID, URL, "Pat Doe", **payload))


# --- names ------------------------------------------------------------------------------------


def test_the_vietnamese_letter_d_with_stroke_is_kept() -> None:
    assert fold("Đỗ Đức, Đà Nẵng") == "do duc da nang"
    assert names_match("Đặng Example", "Dang Example")
    assert not names_match("Đỗ Example", "Olivia Example")


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Thi Lan Nguyen", "Thi Mai Nguyen", False),
        ("Nguyễn Thị Anh", "Nguyễn Văn Anh", False),
        ("Geoffrey E. Hinton", "Geoffrey Everest Hinton", True),
        ("Geoffrey Hinton", "Geoffrey E. Hinton", True),
    ],
)
def test_different_middle_names_are_different_people(a: str, b: str, same: bool) -> None:
    assert names_match(a, b) is same


def test_the_searched_school_does_not_prove_two_records_are_one_person() -> None:
    record = load("orcid_record.json")
    institution = {"display_name": "Rice University"}
    author = {
        "id": OPENALEX_URL,
        "display_name": "Mai Example",
        "last_known_institutions": [institution],
        "affiliations": [
            {"institution": institution, "years": [2015]},
            {"institution": {"display_name": "Acme Labs"}, "years": [2026]},
        ],
    }
    ids = [{"orcid-identifier": {"path": "0000-0000-0000-0001"}}]
    with respx.mock(assert_all_called=False) as router:
        router.get(url__regex=r".*/record$").mock(return_value=httpx.Response(200, json=record))
        router.get(SEARCH).mock(
            return_value=httpx.Response(200, json={"num-found": 1, "result": ids})
        )
        router.get("https://api.openalex.org/institutions").mock(
            side_effect=lambda r: httpx.Response(
                200, json={"results": [{"id": "I1", "display_name": r.url.params["search"]}]}
            )
        )
        router.get("https://api.openalex.org/authors").mock(
            return_value=httpx.Response(200, json={"meta": {"count": 1}, "results": [author]})
        )
        r = find_people(Criteria(schools=("Rice University",), employers=("Acme Labs",)))
    assert len(r.people) == 2


# --- organizations ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("wanted", "listed"),
    [
        ("New York University", "State University of New York"),
        ("York University", "New York University"),
        ("Columbia University", "University of British Columbia"),
        ("Miami University", "University of Miami"),
        ("Hanoi University", "Hanoi University of Science and Technology"),
        ("Hanoi University of Science and Technology", "Hanoi University"),
        ("University of Economics", "University of Economics & Law"),
    ],
)
def test_a_similar_name_is_another_school(wanted: str, listed: str) -> None:
    m = _verdict(Criteria(schools=(wanted,)), education=[_entry(listed, "BA", 2001, 2005)])
    assert m["school"].status == "unknown", m["school"]
    assert not orgs_overlap([wanted], [listed])


@pytest.mark.parametrize(
    ("wanted", "listed"),
    [
        ("Rice University", "William Marsh Rice University"),
        ("University of Texas", "The University of Texas at Austin"),
        ("Vietnam National University", "Vietnam National University, Hanoi"),
    ],
)
def test_a_longer_official_name_is_the_same_school(wanted: str, listed: str) -> None:
    m = _verdict(Criteria(schools=(wanted,)), education=[_entry(listed, "BA", 2001, 2005)])
    assert m["school"].status == "met"


def test_a_broader_name_does_not_prove_the_campus() -> None:
    c = Criteria(schools=("University of California, Berkeley",))
    m = _verdict(c, education=[_entry("University of California", "BA", 2001, 2005)])["school"]
    assert m.status == "partial" and "shorter name" in m.evidence


# --- degree and field -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("wanted", "title", "status"),
    [
        ("physics", "PhD, Physical Therapy", "unknown"),
        ("physics", "PhD, Department of Physics", "met"),
        ("computer science", "Master of Science, Computer Engineering", "unknown"),
        ("computer science", "PhD, Computer and Information Science", "met"),
        ("electrical engineering", "PhD, Electrical & Computer Engineering", "met"),
        ("art", "PhD, Artificial Intelligence", "unknown"),
        ("public policy", "PhD, Public Police Studies", "unknown"),
    ],
)
def test_a_field_is_not_another_field_that_starts_the_same(
    wanted: str, title: str, status: str
) -> None:
    m = _verdict(Criteria(fields=(wanted,)), education=[_entry("X", title, 2001, 2005)])
    assert m["degree"].status == status, m["degree"]


def test_a_predoctoral_post_is_not_a_phd() -> None:
    m = _verdict(Criteria(degree="phd"), education=[_entry("X", "Pre-doctoral fellow", 2001, 2005)])
    assert m["degree"].status == "unknown"


def test_no_degree_asked_means_no_right_degree_claimed() -> None:
    c = Criteria(fields=("psychology",))
    m = _verdict(c, education=[_entry("X", "BA Chemistry", 2001, 2005)], keywords=["psychology"])
    assert m["degree"].status == "partial" and "Right degree" not in m["degree"].evidence


def test_a_verdict_built_from_two_pages_cites_both() -> None:
    degree = hit(S.ORCID, URL, "Pat Doe", education=[_entry("X", "PhD Chemistry", 2001, 2005)])
    topic = hit(S.OPENALEX, OPENALEX_URL, "Pat Doe", topics=["Psychology of teams"])
    m = _judge(Criteria(degree="phd", fields=("psychology",)), degree, topic)["degree"]
    assert m.source_url == URL and OPENALEX_URL in m.evidence


# --- background -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bio",
    [
        "My research examines Vietnamese American literature",
        "I work with Vietnamese refugee families",
        "I am a lecturer at Vietnam National University",
        "I am a Vietnam National University lecturer",
        "I study mothers born in Vietnam",
        "Mothers born in Vietnam are my focus",
        "My parents were born in Vietnam",
        "My mother was born in Vietnam",
        "I was born in Texas and studied Vietnam",
        "I am a Vietnam veteran",
        "I am a Vietnamese restaurant owner",
        "I am a Vietnamese translator",
        "I am not Vietnamese",
        "I am from a lab that studies Vietnam",
        "I am from Vietnam National University",
        "I came from Vietnam Airlines to academia",
        "I am a Vietnamese refugee advocate",
        "Vietnamese student associations in Texas",
        "Vietnamese immigrant health",
    ],
)
def test_writing_about_a_group_is_not_belonging_to_it(bio: str) -> None:
    assert _verdict(VIETNAM, bio=bio)["background"].status == "partial"


@pytest.mark.parametrize(
    "bio",
    [
        "Born in Ho Chi Minh City, Vietnam",
        "I study teams. I am from Vietnam.",
        "She was born and raised in Hue, Vietnam",
        "Pat Doe was born in Vietnam",
        "I am a first generation Vietnamese American",
        "I grew up in Đà Nẵng, Vietnam",
        "I am a Vietnamese computer scientist",
        "I am a Vietnamese researcher, writer and engineer in Texas",
        "I am from Vietnam and work in Texas",
    ],
)
def test_people_who_state_their_background_are_met(bio: str) -> None:
    assert _verdict(VIETNAM, bio=bio)["background"].status == "met"


def test_indiana_is_not_india() -> None:
    c = Criteria(backgrounds=("Indian", "India"))
    m = _verdict(c, education=[_entry("Indiana University", "BA", 2001, 2005, country="US")])
    assert m["background"].status == "unknown"


def test_background_evidence_quotes_the_sentence_that_says_it() -> None:
    bio = "I study teams at work. " * 20 + "I was born in Vietnam. I like tea."
    assert _verdict(VIETNAM, bio=bio)["background"].evidence.endswith("I was born in Vietnam")


# --- location ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("place", "want", "status"),
    [
        ({"city": "Milano", "region": "MI", "country": "IT"}, "Michigan", "unknown"),
        ({"city": "Kansas City", "region": "MO", "country": "US"}, "Kansas", "mismatch"),
        ({"city": "Toronto", "region": "ON", "country": "CA"}, "CA", "mismatch"),
        ({"city": "Davis", "region": "CA", "country": "US"}, "CA", "met"),
        ({"city": "Leeds", "country": "GB"}, "UK", "met"),
        ({"city": "Austin", "region": "TX", "country": "US"}, "USA", "met"),
        ({"city": "Delft", "country": "NL"}, "Netherlands", "unknown"),
        ({"city": "Hà Nội", "country": "VN"}, "Hanoi", "met"),
        ({"city": "Đà Nẵng", "country": "VN"}, "Da Nang", "met"),
        ({"city": "Hồ Chí Minh", "country": "VN"}, "Ho Chi Minh City", "met"),
        ({"city": "Brooklyn", "region": "NY", "country": "US"}, "New York", "met"),
        ({"city": "Manhattan", "region": "KS", "country": "US"}, "New York", "mismatch"),
    ],
)
def test_places_are_not_confused(place: dict[str, Any], want: str, status: str) -> None:
    m = _verdict(Criteria(locations=(want,)), employment=[_entry("Acme", **place)])["location"]
    assert m.status == status, m


def test_a_profile_that_only_names_the_state_matches_it() -> None:
    m = _verdict(Criteria(locations=("California",)), location="California, United States")
    assert m["location"].status == "met"


# --- dates ------------------------------------------------------------------------------------


def test_a_job_without_any_date_is_not_called_current() -> None:
    m = _verdict(Criteria(employers=("Acme",)), employment=[_entry("Acme", start=None)])["employer"]
    assert m.status == "partial" and m.evidence.startswith("Dates not given")


def test_a_job_with_a_future_end_date_is_current() -> None:
    c = Criteria(employers=("Acme",))
    assert _verdict(c, employment=[_entry("Acme", end=2999)])["employer"].status == "met"


def test_a_current_student_is_not_described_as_past() -> None:
    c = Criteria(locations=("Houston",))
    m = _verdict(c, education=[_entry("X", "PhD student", 2025, 2999, city="Houston")])["location"]
    assert m.status == "partial" and not m.evidence.startswith("In the past")


def test_papers_with_a_newer_employer_make_the_older_one_past() -> None:
    old = {"org": "Google (United States)", "start": 2019, "end": 2998}
    new = {"org": "Stanford University", "start": 2024, "end": 2999}
    c = Criteria(employers=("Google",))
    moved = _judge(c, hit(S.OPENALEX, OPENALEX_URL, "Pat Doe", affiliations=[old, new]))["employer"]
    assert moved.status == "partial" and "Papers list Google" in moved.evidence
    alone = _judge(c, hit(S.OPENALEX, OPENALEX_URL, "Pat Doe", affiliations=[old]))["employer"]
    assert alone.status == "met"


# --- sources that fail, and citations ---------------------------------------------------------


def test_records_that_fail_to_load_are_reported_and_stop_early() -> None:
    ids = [{"orcid-identifier": {"path": f"0000-0000-0000-{i:04d}"}} for i in range(150)]
    with respx.mock(assert_all_called=False) as router:
        router.get(SEARCH).mock(
            return_value=httpx.Response(200, json={"num-found": 150, "result": ids})
        )
        records = router.get(url__regex=r".*/record$").mock(return_value=httpx.Response(503))
        r = find_people(Criteria(schools=("Rice University",), degree="phd"))
    note = next(s.note for s in r.steps if s.query == "open full records")
    assert "failed" in note and "503" in note
    assert records.call_count < 4 * (MAX_FAILED_RECORDS + 10)


def test_one_broken_source_does_not_lose_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: Orcid, query: str, rows: int = 100) -> tuple[int, list[str]]:
        raise KeyError("orcid-identifier")

    monkeypatch.setattr(Orcid, "search_ids", broken)
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(503))
        r = find_people(Criteria(schools=("Rice University",), employers=("Acme Labs",)))
    assert any(s.source is S.ORCID and "KeyError" in s.note for s in r.steps)
    assert any(s.source is S.OPENALEX for s in r.steps)


def test_an_unrelated_institution_match_is_not_searched() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(SEARCH).mock(return_value=httpx.Response(200, json={"num-found": 0}))
        router.get("https://api.openalex.org/institutions").mock(
            return_value=httpx.Response(
                200, json={"results": [{"id": "I9", "display_name": "Unrelated College"}]}
            )
        )
        authors = router.get("https://api.openalex.org/authors")
        r = find_people(Criteria(schools=("Rice University",), employers=("Acme Labs",)))
    assert not authors.called
    assert any(s.source is S.OPENALEX and "not in OpenAlex" in s.note for s in r.steps)


def test_brief_output_cites_every_verdict() -> None:
    ids = [{"orcid-identifier": {"path": "0000-0000-0000-0001"}}]
    with respx.mock(assert_all_called=False) as router:
        router.get(url__regex=r".*/record$").mock(
            return_value=httpx.Response(200, json=load("orcid_record.json"))
        )
        router.get(SEARCH).mock(
            return_value=httpx.Response(200, json={"num-found": 1, "result": ids})
        )
        text = people_brief(find_people_json(schools=["Rice University"], degree="phd"))
    verdicts = [line for line in text.splitlines() if line.startswith(("  school:", "  degree:"))]
    assert len(verdicts) == 2 and all(URL in line for line in verdicts)


def test_same_name_and_an_unrelated_shared_org_still_merge() -> None:
    a = hit(S.ORCID, URL, "Mai Example", orgs=["Acme Labs"])
    b = hit(S.OPENALEX, OPENALEX_URL, "Mai Example", orgs=["Acme Labs (United States)"])
    assert len(resolve_identity([a, b])) == 1
