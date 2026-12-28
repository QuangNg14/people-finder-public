"""Whether a page really says something about this person. Every person is invented."""

from __future__ import annotations

import time

import pytest

from core.evidence import (
    Page,
    check_evidence,
    excerpt,
    is_about,
    is_own_site,
    names_agree,
    names_person,
    same_person,
    scrub,
)
from core.links import read_page

SITE = "https://example.org/team"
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
    assert check_evidence("Lan Example", QUOTE, _page(text)) == "page"


def test_a_page_about_the_person_can_be_long() -> None:
    text = "About. " + FILLER + "She is co-founder of Example Tools."
    for title in ("Lan Example", "Lan Example | Blog", "lanx (Lan Example) \u00b7 GitHub"):
        assert check_evidence("Lan Example", QUOTE, _page(text, title)) == "checked"
    page = _page("Lan Example. " + text, "Notes", "https://blog.lanexample.com/about")
    assert check_evidence("Lan Example", QUOTE, page) == "checked"


def test_a_title_with_two_people_is_not_about_either() -> None:
    page = _page(FILLER + QUOTE, "Minh Sample talks to Lan Example")
    assert not is_about("Lan Example", page) and not is_about("Minh Sample", page)
    assert check_evidence("Lan Example", QUOTE, page) == "page"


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


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("Nguy\u1ec5n Lan", "Nguy\u1ec5n Lan\nTh\u1ef1c t\u1eadp sinh\nNguy\u1ec5n Minh\n{q}"),
        ("Anna Smith", "Anna Smith, intern\nJohn Smith, {q}"),
        ("Lan Example", "Lan Example\nIntern\nMinh\n{q}"),
        ("Lan Example", "Lan Example\nIntern\nTu\u1ea5n Anh\n{q}"),
        ("Lan Example", "Lan Example\nIntern\nJ. Sample\n{q}"),
        ("Lan Example", "Lan Example\nIntern\nJan van Berg\n{q}"),
        ("Lan Example", "Lan Example\nIntern\nMinh\nSample\n{q}"),
        ("Lan Example", "Lan Example is an intern. Minh is {q}."),
        ("Lan Example", "Lan Example is an intern. CEO Minh Sample, {q}."),
        ("Lan Example", "Lan Example ph\u1ecfng v\u1ea5n anh Tu\u1ea5n, {q}."),
        ("Lan Example", "Lan Example ph\u1ecfng v\u1ea5n b\u1ea1n H\u01b0\u01a1ng, {q}."),
    ],
)
def test_no_kind_of_neighbour_lends_their_fact(name: str, text: str) -> None:
    assert check_evidence(name, QUOTE, _page(text.format(q=QUOTE) + "\n" + FILLER)) == "page"


@pytest.mark.parametrize(
    "text",
    [
        "Other speakers: Minh Sample, {q}",
        "Minh Sample\n{q}",
        "Your host\nMinh\n{q}",
        "Minh is {q}.",
    ],
)
def test_a_page_titled_with_their_name_still_mentions_others(text: str) -> None:
    page = _page(
        f"Lan Example is an intern.\n{FILLER}\n{text.format(q=QUOTE)}", "Lan Example | DevConf"
    )
    assert check_evidence("Lan Example", QUOTE, page) == "page"


@pytest.mark.parametrize(
    "text",
    [
        "Lan Example\nSenior Software Engineer\nBased in Ho Chi Minh City",
        "Lan Example\nHead of Product at Sample Corp\nBased in Ho Chi Minh City",
        "Lan Example lives and works at Sample Corp in Vietnam. She is based in Ho Chi Minh City.",
        "Lan Example\nCTO & Co-Founder\nLinkedIn\nBased in Ho Chi Minh City",
    ],
)
def test_job_titles_and_companies_are_not_other_people(text: str) -> None:
    quote = "Based in Ho Chi Minh City"
    assert check_evidence("Lan Example", quote, _page(text + "\n" + FILLER)) == "checked"


@pytest.mark.parametrize(
    ("name", "written"),
    [
        ("Nguy\u1ec5n Minh Anh", "Minh Anh Nguyen"),
        ("Minh Anh Nguyen", "Nguy\u1ec5n Minh Anh"),
        ("Jean-Luc Example", "Jean-Luc Example"),
        ("Jean Luc Example", "Jean-Luc Example"),
        ("Lan O'Sample", "Lan O\u2019Sample"),
        ("Nguy\u1ec5n Lan", "Ch\u1ecb Nguy\u1ec5n Lan"),
    ],
)
def test_name_order_and_hyphens_do_not_hide_a_person(name: str, written: str) -> None:
    page = _page(f"{written} is {QUOTE}. {FILLER}")
    assert check_evidence(name, QUOTE, page) == "checked"


def test_a_missing_middle_name_is_a_question_not_a_no() -> None:
    page = _page(f"Lan Nguyen is {QUOTE}. {FILLER}")
    assert check_evidence("Nguy\u1ec5n Th\u1ecb Lan", QUOTE, page) == "open"


@pytest.mark.parametrize(
    ("name", "other"),
    [
        ("Minh Nguyen", "Anh Minh Nguyen"),
        ("Pierre Martin", "Jean-Pierre Martin"),
        ("Anna Smith", "Anna Smith-Jones"),
    ],
)
def test_a_longer_name_is_someone_else(name: str, other: str) -> None:
    assert check_evidence(name, QUOTE, _page(f"{other} is {QUOTE}. {FILLER}")) == "open"


@pytest.mark.parametrize(
    ("name", "written", "same"),
    [
        ("Lan Nguyen", "Nguy\u1ec5n Lan", True),
        ("Lan Nguyen", "Lan Nguyen (she/her)", True),
        ("Lan Example", "Lan T. Example", True),
        ("Ph\u1ea1m Dung", "Ph\u1ea1m D\u0169ng", False),
        ("Lan Example", "Example Corp", False),
        ("Lan Example", "", False),
    ],
)
def test_two_written_names_agree(name: str, written: str, same: bool) -> None:
    assert names_agree(name, written) is same


@pytest.mark.parametrize(
    ("title", "heading", "url", "own"),
    [
        ("Lan Example, Product Designer", "", "https://lx.example.net/", True),
        ("Hi, I'm Lan Example", "", "https://lx.example.net/", True),
        ("Home", "Lan Example", "https://lx.example.net/", True),
        ("Home", "", "https://lanexample.com/about", True),
        ("Links", "", "https://linktr.ee/lanexample", True),
        ("Blog", "", "https://lanexample.github.io/", True),
        ("Lan Example | Minh Cast", "", "https://cast.example.net/episodes/12", False),
        ("Lan Example, Minh Sample", "", "https://cast.example.net/", False),
        ("Example Corp", "Our team", "https://corp.example.net/", False),
    ],
)
def test_which_pages_a_person_runs(title: str, heading: str, url: str, own: bool) -> None:
    assert is_own_site("Lan Example", Page(url, title, "x", "", heading)) is own


def _news(text: str, html: str = "") -> Page:
    return Page("https://news.example/1", "News", f"{text}\n{FILLER}", html)


def test_a_namesake_in_the_news_is_never_confirmed() -> None:
    arrest = "Police arrested Lan Example on Monday."
    for org, more in (("Google", "Follow us on Google News"), ("Facebook", "Facebook"),
                      ("Base", "The base is closed")):  # fmt: skip
        page = _news(f"{arrest}\n{more}")
        assert same_person("Lan Example", page, site="", org=org) == "open"
    page = _news(f"{arrest} Follow Google News.")
    assert same_person("Lan Example", page, site="", org="Google") == "open"
    page = _news(arrest, '<a href="https://dev.to/other">x</a>')
    assert same_person("Lan Example", page, site="https://dev.to/lanx", org="") == "open"


def test_a_second_tie_confirms_content() -> None:
    page = _news("Lan Example of Example Tools spoke.")
    assert same_person("Lan Example", page, site="", org="Example Tools") == "checked"
    page = _news("Lan Example spoke.", '<a href="https://www.lanx.example.net/talks">x</a>')
    assert same_person("Lan Example", page, site="https://lanx.example.net/", org="") == "checked"
    post = Page("https://blog.lanexample.com/post", "Notes", FILLER, "")
    assert same_person("Lan Example", post, site="https://lanexample.com/", org="") == "checked"


@pytest.mark.parametrize(
    "title",
    [
        "Lan Example,", "Lan Example, (CEO)", "Lan Example, \u521b\u59cb\u4eba",
        "Lan Example,  | DevConf", "Lan Example, \u5275\u696d\u8005 | DevConf",
        "Lan Example, \u043e\u0441\u043d\u043e\u0432\u0430\u0442\u0435\u043b\u044c | DevConf",
    ],
)  # fmt: skip
def test_a_title_with_nothing_readable_after_a_comma_is_fine(title: str) -> None:
    page = read_page(SITE, f"<title>{title}</title><p>Lan Example is {QUOTE}. {FILLER}</p>")
    assert check_evidence("Lan Example", QUOTE, page) == "checked"


@pytest.mark.parametrize("html", [
    "<p>" + "The " * 100_000,
    "<title>" + "Lan Example " * 4_000 + "</title>",
    "<h1>" + "Lan Example " * 4_000 + "</h1>",
])  # fmt: skip
def test_a_hostile_page_is_read_quickly(html: str) -> None:
    started = time.perf_counter()
    check_evidence("Lan Example", QUOTE, read_page(SITE, f"{html}<p>Lan Example is {QUOTE}.</p>"))
    assert time.perf_counter() - started < 5


def test_a_repetitive_page_is_read_quickly() -> None:
    rows = "\n".join(f"Lan Example\nIntern\nMinh Sample\n{QUOTE}" for _ in range(20_000))
    began = time.monotonic()
    assert check_evidence("Lan Example", QUOTE, _page(rows)) == "page"
    assert time.monotonic() - began < 5


@pytest.mark.parametrize(
    "private",
    ["lan [at] example [dot] org", "0900,000,000", "0900\u00b7000\u00b7000", "+84.900.000.000",
     "84.900.000.000"],
)  # fmt: skip
def test_disguised_contact_details_are_removed(private: str) -> None:
    assert scrub(f"Reach Lan: {private} today") == "Reach Lan: today"


@pytest.mark.parametrize(
    "kept",
    [
        "\u0111\u1ea1t 10.000.000 l\u01b0\u1ee3t t\u1ea3i",
        "Meetup 2026-02-17 19:30",
        "raised 10,000,000 dollars",
        "in 2015, 2016, 2017",
    ],
)
def test_large_numbers_and_times_stay(kept: str) -> None:
    assert scrub(kept) == kept


def test_a_phone_after_a_date_is_still_removed() -> None:
    assert scrub("On 2026-02-17 0900 000 000 rang") == "On 2026-02-17 rang"


@pytest.mark.parametrize(
    ("name", "text", "quote"),
    [
        (
            "L\u00ea Lan V\u00ed D\u1ee5",
            "Self-Improvement\nM\u00ecnh l\u00e0 L\u00ea Lan V\u00ed D\u1ee5, doanh nh\u00e2n.",
            "M\u00ecnh l\u00e0 L\u00ea Lan V\u00ed D\u1ee5",
        ),
        (
            "Kai V\u00ed D\u1ee5",
            "Kai V\u00ed D\u1ee5\nHost\nAnh Kai V\u00ed D\u1ee5 s\u1ebd d\u1eabn d\u1eaft",
            "Kai V\u00ed D\u1ee5 s\u1ebd d\u1eabn d\u1eaft",
        ),
        (
            "Kai V\u00ed D\u1ee5",
            "MC Kai V\u00ed D\u1ee5 s\u1ebd d\u1eabn d\u1eaft ch\u01b0\u01a1ng tr\u00ecnh",
            "s\u1ebd d\u1eabn d\u1eaft ch\u01b0\u01a1ng tr\u00ecnh",
        ),
        (
            "Kai V\u00ed D\u1ee5",  # "owner of" and "has" differ from forms of address by an accent
            "Kai V\u00ed D\u1ee5 l\u00e0 ch\u1ee7 Orbit Labs, c\u00f3 Orbit Labs t\u1eeb 2015.",
            "ch\u1ee7 Orbit Labs, c\u00f3 Orbit Labs t\u1eeb 2015",
        ),
        (
            "Kai V\u00ed D\u1ee5",  # "fellow Vietnamese", "children", and "folks" name nobody
            "Kai V\u00ed D\u1ee5 gi\u00fap c\u00e1c b\u1ea1n IT, tr\u1ebb em Hu\u1ebf, "
            "anh em Tech, s\u00e1ng l\u1eadp Orbit Labs.",
            "s\u00e1ng l\u1eadp Orbit Labs",
        ),
        (
            "Kai V\u00ed D\u1ee5",
            "Kai V\u00ed D\u1ee5 l\u00e0 MC. Sau \u0111\u00f3 anh Kai m\u1edf Orbit Labs.",
            "anh Kai m\u1edf Orbit Labs",
        ),
    ],
)
def test_vietnamese_introductions_are_about_the_person(name: str, text: str, quote: str) -> None:
    assert check_evidence(name, quote, _page(f"{text}\n{FILLER}")) == "checked"


@pytest.mark.parametrize(
    ("name", "other"),
    [
        ("Tr\u1ea7n Minh", "Tr\u1ea7n Minh An"),
        ("Nguy\u1ec5n Huy\u1ec1n", "Nguy\u1ec5n Huy\u1ec1n My"),
        ("Lan Nguyen", "An Lan Nguyen"),
    ],
)
def test_short_vietnamese_names_are_not_english_words(name: str, other: str) -> None:
    assert check_evidence(name, QUOTE, _page(f"{other} is {QUOTE}. {FILLER}")) == "open"


@pytest.mark.parametrize(
    "url",
    [
        "https://cs.example.edu/~lx/",
        "https://sites.google.com/view/lx",
        "https://medium.com/@lx",
    ],
)
def test_a_personal_space_on_a_larger_site_is_theirs(url: str) -> None:
    assert is_own_site("Lan Example", Page(url, "Lan Example", "x", ""))


def test_a_company_post_on_the_saved_site_is_left_to_check() -> None:
    post = Page("https://tools.example.net/news", "News", f"Minh Sample joins. {FILLER}", "")
    assert same_person("Lan Example", post, site="https://tools.example.net", org="") == "open"


def test_an_organization_before_a_job_title_is_still_theirs() -> None:
    page = _news("Example Tools CEO Lan Example spoke.")
    assert same_person("Lan Example", page, site="", org="Example Tools") == "checked"


def test_text_without_punctuation_is_read_quickly() -> None:
    words = " ".join(f"word {QUOTE} lan example" for _ in range(40_000))
    began = time.monotonic()
    check_evidence("Lan Example", QUOTE, _page(words))
    assert time.monotonic() - began < 8


def test_a_phone_written_like_an_amount_is_removed_after_a_contact_word() -> None:
    for word in ("Zalo", "Mobile:", "Cell", "\u0110T:", "sdt", "\u0110i\u1ec7n tho\u1ea1i:"):
        assert scrub(f"{word} 903.456.789") == word.rstrip()
    for figure in (
        "raised 903.456.789 dong", "Led mobile: 10,000,000 users", "mobile: 10.000.000 users",
        "T-Mobile, 100,000,000 customers",
    ):  # fmt: skip
        assert scrub(figure) == figure
    assert scrub("from 01/2015 - 06/2019") == "from 01/2015 - 06/2019"


@pytest.mark.parametrize(
    "text",
    [
        "Lan Nguyen is a designer in Hanoi. Minh Nguyen is the founder of Orbit Labs.",
        "Lan Nguyen is a designer in Hanoi, and anh Minh is the founder of Orbit Labs.",
    ],
)
def test_a_colleague_with_a_word_of_their_other_name_is_someone_else(text: str) -> None:
    page = _page(f"{text} {FILLER}")
    also = ["Nguyen Thi Minh Lan"]
    assert check_evidence("Lan Nguyen", "founder of Orbit Labs", page, also) == "page"


def test_a_form_of_address_with_their_nickname_is_them() -> None:
    page = _page(
        f"Kai V\u00ed D\u1ee5 l\u00e0 MC, sau \u0111\u00f3 anh Tony l\u00e0 {QUOTE}. {FILLER}"
    )
    assert check_evidence("Kai V\u00ed D\u1ee5", QUOTE, page, aliases=["Tony"]) == "checked"


def test_an_email_written_with_spaces_is_removed_but_a_job_at_a_site_stays() -> None:
    assert scrub("write lan.photo @ example.com now") == "write now"
    assert scrub("write lan@ mail.example.com now") == "write now"
    assert scrub("write Lan @ Gmail.com now") == "write now"
    for kept in (
        "engineer @ example.com", "Instagram @lan.example", "meet @ 5.30pm",
        "Co-founder @ Example.com since 2021", "co-founder @ example.com", "PM @ Example.com",
        "K\u1ef9 s\u01b0 @ Example.com",
    ):  # fmt: skip
        assert scrub(kept) == kept


def test_one_endless_word_is_scrubbed_quickly() -> None:
    started = time.perf_counter()
    assert scrub("a" * 20_000) == "a" * 20_000
    assert time.perf_counter() - started < 1


def test_an_excerpt_carries_the_name_and_the_lines_around_the_quote() -> None:
    above, below = ("\n".join(f"{at} line {i}" for i in range(20)) for at in ("Above", "Below"))
    near = "Lan Example\nDesigner\nCo-founder of Example Tools?\nCall 0912 345 678"
    text = f"{above}\n{near}\n{below}"
    lines = excerpt("Lan Example", QUOTE, _page(text, title="Speakers")).split("\n")
    assert lines[0] == "Speakers"
    assert {"Lan Example", "Designer", "Co-founder of Example Tools?"} <= set(lines)
    assert {"Above line 19", "Below line 0"} <= set(lines)
    assert not {"Above line 5", "Below line 15"} & set(lines)
    assert not any("0912" in line for line in lines)


def test_an_excerpt_shows_the_place_that_is_about_them() -> None:
    text = f"Minh Sample\nco-founder of Example Tools\n{FILLER}\nLan Example, {QUOTE} since May."
    assert "since May" in excerpt("Lan Example", QUOTE, _page(text))


def test_an_excerpt_of_one_endless_line_stays_short() -> None:
    text = f"Lan Example is {QUOTE}. " + FILLER * 5
    assert len(excerpt("Lan Example", QUOTE, _page(text)).split()) < 250


def test_a_quote_without_a_word_has_no_lines_and_does_not_fail() -> None:
    page = Page("https://example.org", "Lan Example", "Lan Example founded Example Tools.", "")
    for quote in ("", "\u2014", "\U0001f600"):
        assert excerpt("Lan Example", quote, page) == ""
