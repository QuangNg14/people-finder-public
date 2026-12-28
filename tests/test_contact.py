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
        (OWN, "<p>For work inquiries: lanexample@gmail.com</p>", "lanexample@gmail.com"),
        (OWN, "<p>Please don't hesitate to email me: hi@lanexample.dev</p>", "hi@lanexample.dev"),
    ],
)  # fmt: skip
def test_a_work_address_published_for_contact_is_shown(url: str, body: str, address: str) -> None:
    assert _page(url, body) == address


@pytest.mark.parametrize(
    ("why", "url", "body"),
    [
        ("a private address", OWN, "<p>Email: lanexample@gmail.com</p>"),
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
