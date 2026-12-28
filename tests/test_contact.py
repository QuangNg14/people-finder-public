"""Which published addresses may be shown. Every person, address and organization is invented."""

from __future__ import annotations

import pytest

from core.contact import work_email
from core.links import read_page

NAME = "Lan Example"
FACULTY = "https://psych.example.edu/people/lan-example"
OWN = "https://lanexample.dev/"
PAPER = "https://journal.example/article/12"


def _page(url: str, body: str, title: str = NAME) -> str:
    return work_email(NAME, read_page(url, f"<title>{title}</title><h1>{title}</h1>{body}"))


@pytest.mark.parametrize(
    ("url", "body", "address"),
    [
        (FACULTY, "<p>Email: lan.example@example.edu</p>", "lan.example@example.edu"),
        (FACULTY, "<a href='mailto:lexample@example.edu?subject=Hi'>Write</a>",
         "lexample@example.edu"),
        (FACULTY, "<h3>Contact</h3><p>le2134@psych.example.edu</p>", "le2134@psych.example.edu"),
        (OWN, "<p>Get in touch: hello@lanexample.dev</p>", "hello@lanexample.dev"),
        (OWN, "<p>Liên hệ: lan@orbit.example</p>", "lan@orbit.example"),
        (OWN, "<p>For work inquiries: lan_example@gmail.com</p>", "lan_example@gmail.com"),
        # A place or a unit with one of their names is not another person.
        (FACULTY, "<p>Example University</p><p>Example Lab</p><p>Email: lexample@example.edu</p>",
         "lexample@example.edu"),
        # Someone far from the address may share a name with them.
        (FACULTY, "<p>Email: example@example.edu</p>" + "<p>A paper on memory.</p>" * 8
         + "<p>Former student: Minh Example</p>", "example@example.edu"),
        (OWN, "<p>Please don't hesitate to email me: hi@lanexample.dev</p>", "hi@lanexample.dev"),
    ],
)  # fmt: skip
def test_a_work_address_published_for_contact_is_shown(url: str, body: str, address: str) -> None:
    assert _page(url, body) == address


@pytest.mark.parametrize(
    ("why", "url", "body"),
    [
        ("a private address", OWN, "<p>Email: lan_example@gmail.com</p>"),
        ("nothing invites contact", FACULTY, "<p>Login lan.example@example.edu failed</p>"),
        ("a shared inbox", FACULTY, "<p>Email: info@example.edu</p>"),
        ("a colleague", FACULTY, "<p>Email: minh.sample@example.edu</p>"),
        ("a colleague on their site", OWN, "<p>Contact Minh: minh@sample.example</p>"),
        ("a colleague at their domain", OWN, "<p>Contact Minh: minh@lanexample.dev</p>"),
        ("someone else's directory", "https://people-directory.example/lan-example",
         "<p>Email: lan.example@example.edu</p>"),
        ("GitHub", "https://github.com/lanexample", "<p>Email: lan@orbit.example</p>"),
        ("asked not to", OWN, "<p>Email: hi@lanexample.dev</p><p>Please do not contact me with "
         "offers.</p>"),
        ("no cold email", OWN, "<p>Email: hi@lanexample.dev. No unsolicited messages.</p>"),
        ("asked not to, Vietnamese", OWN, "<p>Email: hi@lanexample.dev</p><p>Vui lòng không gửi "
         "email quảng cáo.</p>"),
        ("sales, asked not to", OWN, "<p>Email: hi@lanexample.dev</p><p>Please do not send me "
         "sales pitches by email.</p>"),
        ("unsolicited", OWN, "<p>Email: hi@lanexample.dev</p><p>I don't respond to unsolicited "
         "email.</p>"),
        ("spam, Vietnamese", OWN, "<p>Email: hi@lanexample.dev</p><p>Vui lòng không spam.</p>"),
        ("the platform's own address", "https://linktr.ee/lanexample",
         "<p>Contact us: hello@linktr.ee</p>"),
        ("the platform's own address", "https://lanexample.substack.com/",
         "<p>Contact: info@substack.com</p>"),
        ("someone with the same family name", FACULTY,
         "<p>Lab contact: Prof. Minh Example, example@example.edu</p>"),
        ("the same, on the line before", FACULTY,
         "<p>Prof. Minh Example</p><p>Room 5</p><p>Email: example@example.edu</p>"),
        ("the same, only as a link", FACULTY, "<a href='mailto:example@example.edu'>Write</a>"
         + "<p>A paper on memory.</p>" * 8 + "<p>Lab head: Prof. Minh Example</p>"),
        ("someone with the same given name", "https://orbit.example/team/lan-example",
         "<p>Media contact: Tran Lan, lan@orbit.example</p>"),
        ("a course with their initials", FACULTY,
         "<p>Email the course staff: le101@example.edu</p>"),
        ("a course, only as a link", FACULTY, "<a href='mailto:le101@example.edu'>Staff</a>"),
        ("written to stay unread", OWN, "<p>Email: hi [at] lanexample [dot] dev</p>"),
        ("only in a comment", OWN, "<!-- <a href='mailto:hi@lanexample.dev'>x</a> -->"),
        ("a phone", OWN, "<p>Contact: 0912 345 678</p>"),
    ],
)  # fmt: skip
def test_any_other_address_stays_hidden(why: str, url: str, body: str) -> None:
    assert _page(url, body) == "", why


def test_a_paper_gives_only_its_corresponding_author() -> None:
    title = "Memory in bilingual adults"
    authors = "<p>Lan Example, Minh Sample</p>"
    line = "<p>Corresponding author: Lan Example, l.example@example.edu</p>"
    assert _page(PAPER, authors + line, title) == "l.example@example.edu"
    other = "<p>Correspondence: Minh Sample, minh@example.edu</p>"
    assert _page(PAPER, authors + other, title) == ""
    assert _page(PAPER, authors + "<p>Email: l.example@example.edu</p>", title) == ""


def test_a_page_that_does_not_name_them_gives_nothing() -> None:
    page = read_page("https://orbit.example/team", "<title>Team</title><p>Email: lan@orbit.example")
    assert work_email(NAME, page) == ""
    assert work_email(NAME, None) == ""


def test_a_middle_initial_is_still_the_same_person() -> None:
    body = "<p>Lan T. Example studies memory.</p><p>Email: example@example.edu</p>"
    body += "<p>The lab looks at how adults learn two languages.</p>" * 20
    url = "https://example.edu/directory/17"
    assert _page(url, body, "Lan T. Example | Department of Psychology") == "example@example.edu"
    assert _page(url, body, "Minh T. Example | Department of Psychology") == ""
