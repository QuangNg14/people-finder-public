"""Whether a page really says something about this person. Every person is invented."""

from __future__ import annotations

import pytest

from core.evidence import Page, check_evidence, is_about, names_person, scrub

FILLER = "nothing to see in this sentence, it only makes the page long enough. " * 40
QUOTE = "co-founder of Example Tools"


def _page(text: str, title: str = "Team", url: str = "https://example.org/team") -> Page:
    return Page(url, title, text, "")


@pytest.mark.parametrize(
    "text",
    [
        "Lan Example is co-founder of Example Tools in Hanoi.",
        "Lan Example\nCo-founder of Example Tools",
        "CEO Lan Example, co-founder of Example Tools",
        "Our co-founder of Example Tools, Lan Example, speaks today.",
    ],
)
def test_a_quote_beside_the_name_is_checked(text: str) -> None:
    assert check_evidence("Lan Example", QUOTE, _page(text)) == "checked"


@pytest.mark.parametrize(
    "text",
    [
        "Lan Example, designer. " + FILLER + "Minh Sample, co-founder of Example Tools",
        "Lan Example\nIntern\nMinh Sample\nco-founder of Example Tools",
        "Lan Example is an intern. Minh Sample is co-founder of Example Tools.",
        "Minh Sample\nco-founder of Example Tools\nLan Example\nIntern",
        "Minh Sample is co-founder of Example Tools and hired Lan Example.",
    ],
)
def test_a_neighbours_fact_is_not_theirs(text: str) -> None:
    assert check_evidence("Lan Example", QUOTE, _page(text)) == "open"


def test_a_page_about_the_person_can_be_long() -> None:
    text = "About. " + FILLER + "She is co-founder of Example Tools."
    for title in ("Lan Example", "Lan Example | Blog", "lanx (Lan Example) \u00b7 GitHub"):
        assert check_evidence("Lan Example", QUOTE, _page(text, title)) == "checked"
    page = _page("Lan Example. " + text, "Notes", "https://blog.lanexample.com/about")
    assert check_evidence("Lan Example", QUOTE, page) == "checked"


def test_a_title_with_two_people_is_not_about_either() -> None:
    page = _page(FILLER + QUOTE, "Minh Sample talks to Lan Example")
    assert not is_about("Lan Example", page) and not is_about("Minh Sample", page)
    assert check_evidence("Lan Example", QUOTE, page) == "open"


def test_one_or_two_words_prove_nothing() -> None:
    page = _page("Lan Example founder in Hanoi, Vietnam.")
    assert check_evidence("Lan Example", "founder", page) == "open"
    assert check_evidence("Lan Example", "", page) == "open"


@pytest.mark.parametrize(
    ("name", "other"),
    [
        ("Lan Nguyen", "Nguy\u1ec5n Lan H\u01b0\u01a1ng"),
        ("Nguy\u1ec5n Th\u1ecb Lan", "Nguy\u1ec5n Lan Anh"),
        ("Tr\u1ea7n Minh", "Tr\u1ea7n Minh \u0110\u1ee9c"),
        ("Ph\u1ea1m Dung", "Ph\u1ea1m D\u0169ng"),
    ],
)
def test_similar_vietnamese_names_are_never_confirmed(name: str, other: str) -> None:
    page = _page(f"{other} is co-founder of Example Tools. {FILLER}")
    assert check_evidence(name, QUOTE, page) != "checked"
    assert names_person(name, page) != "checked"


@pytest.mark.parametrize(
    ("name", "written"),
    [
        ("Lan Nguyen", "Nguy\u1ec5n Lan"),
        ("Nguy\u1ec5n H\u00f2a", "Nguy\u1ec5n Ho\u00e0"),
        ("\u0110\u1ed7 V\u00ed D\u1ee5", "\u00d0\u1ed7 V\u00ed D\u1ee5"),
        ("Vi Du Thi Lan", "V\u00ed D\u1ee5 Th\u1ecb Lan"),
    ],
)
def test_the_same_name_written_differently_is_the_same(name: str, written: str) -> None:
    page = _page(f"{written} is co-founder of Example Tools. {FILLER}")
    assert check_evidence(name, QUOTE, page) == "checked"


def test_a_page_that_never_names_the_person_is_not_evidence() -> None:
    assert check_evidence("Lan Example", QUOTE, _page(FILLER + QUOTE)) == "absent"


def test_unreadable_pages_are_left_for_the_user_to_open() -> None:
    assert check_evidence("Lan Example", QUOTE, None) == "open"
    assert check_evidence("Lan Example", QUOTE, _page("Enable JavaScript")) == "open"


def test_a_single_name_is_too_common_to_rule_in_or_out() -> None:
    assert check_evidence("Lan", QUOTE, _page(FILLER + QUOTE)) == "open"


def test_a_page_that_only_uses_a_nickname_is_left_to_check() -> None:
    page = _page("runi is co-founder of Example Tools. " + FILLER)
    assert check_evidence("Lan Example", QUOTE, page) == "absent"
    assert check_evidence("Lan Example", QUOTE, page, ["runi"]) == "open"
    assert check_evidence("Lan Example", QUOTE, _page(FILLER + "prunings"), ["runi"]) == "absent"


@pytest.mark.parametrize(
    "private",
    [
        "lan@example.org", "lan(at)example.org", "lan [at] example.org", "+84 900 000 000",
        "0900\u2013000\u2013000", "0900/000/000", "0900.000.000", "8123 4567", "1900 1234",
        "81234567",
    ],
)  # fmt: skip
def test_contact_details_are_removed(private: str) -> None:
    left = scrub(f"Reach Lan: {private} today")
    assert left == "Reach Lan: today"


@pytest.mark.parametrize(
    "kept",
    ["worked there 2015 - 2019", "since 2026-02-17", "on 17/02/2026", "2015 \u2013 2019",
     "Founder @ example.com", "grew to $18,000 a month in 2024"],
)  # fmt: skip
def test_dates_and_figures_stay(kept: str) -> None:
    assert scrub(kept) == kept
