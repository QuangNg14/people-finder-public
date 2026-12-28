"""The search and content tools as a Claude chat sees them. Every person is invented."""

from __future__ import annotations

from typing import Any

import pytest

from core import chat

LAN: dict[str, Any] = {
    "name": "Lan Example",
    "aliases": [],
    "headline": "Founder, Example Tools",
    "organization": "Example Tools",
    "note": "The page is from 2021.",
    "location": "Hanoi",
    "website": "https://lan.example.org",
    "profiles": [],
    "listed": {},
    "linked": {},
    "identifiers": {"github": "lanexample"},
    "traits": [
        {"label": "Founder", "status": "met", "evidence": "co-founder of Example Tools",
         "source_url": "https://example.org/team", "check": "checked"},
        {"label": "In Hanoi", "status": "unknown", "evidence": "", "source_url": None,
         "check": None},
    ],
    "confirmed": 1,
    "to_check": 0,
    "of": 2,
    "score": 0.5,
    "links": [
        {"platform": "youtube", "url": "https://www.youtube.com/@lanx", "handle": "lanx",
         "basis": "own", "found_on": "https://lan.example.org"},
        {"platform": "x", "url": "https://x.com/lanx", "handle": "lanx", "basis": "search",
         "found_on": None},
    ],
}  # fmt: skip


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    calls: list[Any] = []

    def search(description: str, **kw: Any) -> dict[str, Any]:
        calls.append((description, kw))
        return {"description": description, "traits": ["Founder", "In Hanoi"], "people": [LAN],
                "not_confirmed": 1, "notes": ["Not searched, no key set: Exa."],
                "web_searches": [], "declined": ""}  # fmt: skip

    def profile(person: dict[str, Any]) -> dict[str, Any]:
        calls.append(person)
        return {"name": person["name"], "website": "", "links": LAN["links"], "notes": [],
                "work_email": person.get("work_email"), "work_page": person.get("work_page"),
                "items": [{"kind": "podcast", "title": "A talk", "url": "https://pod.example/1",
                           "date": "2026-01-02", "check": "open"}]}  # fmt: skip

    monkeypatch.setattr(chat, "search", search)
    monkeypatch.setattr(chat, "profile", profile)
    monkeypatch.setattr(chat, "refusal", lambda text: "Private." if "ex-partner" in text else "")
    return calls


def test_a_result_says_how_far_to_trust_each_claim_and_account(asked: list[Any]) -> None:
    out = chat.search_people("founders in Hanoi")
    (p,) = out["people"]
    assert p["match"] == "1 of 2 confirmed, 0 to check"
    assert p["traits"][0] == {
        "trait": "Founder", "status": "met", "how_sure": "quote found",
        "quote": "co-founder of Example Tools", "page": "https://example.org/team",
    }  # fmt: skip
    assert p["traits"][1] == {"trait": "In Hanoi", "status": "not found"}
    assert [(a["platform"], a["how_found"]) for a in p["accounts"]] == [
        ("youtube", "they list it"),
        ("x", "found by search, check it is them"),
    ]
    assert out["dropped_without_evidence"] == 1 and out["notes"] and p["note"]
    searches = out["search_in_your_own_accounts"]
    assert set(searches) == {
        "linkedin", "facebook", "instagram", "threads", "x", "youtube", "google"
    }  # fmt: skip
    assert all(url.endswith("NAME") for url in searches.values())


def test_content_for_someone_just_found_uses_everything_known(asked: list[Any]) -> None:
    (p,) = chat.search_people("founders in Hanoi")["people"]
    out = chat.person_content(p["id"])
    assert asked[-1] == LAN
    assert out["content"][0] == {
        "kind": "podcast", "title": "A talk", "url": "https://pod.example/1",
        "date": "2026-01-02", "how_sure": "check it is them",
    }  # fmt: skip
    searches = out["search_in_your_own_accounts"]
    assert searches["linkedin"].endswith("keywords=Lan%20Example")
    assert searches["google"].endswith("+Lan%20Example%20Example%20Tools")


def test_content_for_someone_named_in_the_chat(asked: list[Any]) -> None:
    chat.person_content("Minh Sample", headline="Designer", website="https://minh.example.net")
    assert asked[-1] == {
        "name": "Minh Sample", "headline": "Designer", "website": "https://minh.example.net",
    }  # fmt: skip


@pytest.mark.parametrize("wrong", ["p-0123456789", "p-0123", "P-01 23456789", "p-xyz"])
def test_an_old_or_broken_id_is_never_taken_for_a_name(asked: list[Any], wrong: str) -> None:
    with pytest.raises(ValueError, match="Search again"):
        chat.person_content(wrong)
    with pytest.raises(ValueError, match="Search again"):
        chat.search_people("founders in Hanoi", exclude=[wrong])
    assert asked == []


def test_a_name_is_required(asked: list[Any]) -> None:
    with pytest.raises(ValueError, match="name"):
        chat.person_content("  ")
    assert asked == []


def test_an_id_works_with_stray_spaces_or_capitals(asked: list[Any]) -> None:
    (p,) = chat.search_people("founders in Hanoi")["people"]
    chat.person_content(f" {p['id'].upper()} ")
    assert asked[-1] == LAN


def test_a_website_can_be_given_without_https(asked: list[Any]) -> None:
    chat.person_content("Minh Sample", website="minh.example.net")
    assert asked[-1]["website"] == "https://minh.example.net"


def test_a_profile_given_as_the_website_is_used_as_a_profile(asked: list[Any]) -> None:
    chat.person_content("Minh Sample", website="linkedin.com/in/minh-sample")
    assert (asked[-1]["website"], asked[-1]["profiles"]) == (
        "", ["https://linkedin.com/in/minh-sample"],
    )  # fmt: skip


def test_what_the_user_adds_about_someone_found_is_used(asked: list[Any]) -> None:
    (p,) = chat.search_people("founders in Hanoi")["people"]
    chat.person_content(p["id"], website="https://new.example.net")
    assert asked[-1] == LAN | {"website": "https://new.example.net"}
    chat.person_content(p["id"])
    assert asked[-1] == LAN


@pytest.mark.parametrize(
    "page",
    ["https://www.linkedin.com/company/example-tools", "https://www.youtube.com/watch?v=abc"],
)
def test_a_page_that_is_not_their_site_never_replaces_it(asked: list[Any], page: str) -> None:
    (p,) = chat.search_people("founders in Hanoi")["people"]
    out = chat.person_content(p["id"], website=page)
    assert asked[-1] == LAN
    assert any("not used" in n for n in out["notes"])


def test_words_that_start_like_an_id_are_not_one(asked: list[Any]) -> None:
    chat.person_content("P-Thanh Example")
    assert asked[-1]["name"] == "P-Thanh Example"
    chat.search_people("founders in Hanoi", like="P-12 school founder in Hanoi")
    assert asked[-1][1]["like"] == "P-12 school founder in Hanoi"


def test_ids_can_be_left_out_of_a_new_search(asked: list[Any]) -> None:
    (p,) = chat.search_people("founders in Hanoi")["people"]
    chat.search_people("founders in Hanoi", exclude=[p["id"], "Minh Sample"])
    assert asked[-1][1]["exclude"] == ["Lan Example", "Minh Sample"]


def test_content_about_a_private_person_is_declined(asked: list[Any]) -> None:
    out = chat.person_content("Minh Sample", headline="my ex-partner")
    assert (out["declined"], out["content"], out["accounts"]) == ("Private.", [], [])
    assert asked == []


def test_registry_evidence_is_shown_with_the_rest(
    asked: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    record = {"label": "Phd", "status": "met", "evidence": "PhD, Example University",
              "source_url": "https://orcid.example/1", "check": "record"}  # fmt: skip
    missing = {"label": "Field", "status": "unknown", "evidence": "", "source_url": None,
               "check": None}  # fmt: skip
    monkeypatch.setitem(LAN, "registry_traits", [record, missing])
    (p,) = chat.search_people("founders in Hanoi")["people"]
    assert [t["trait"] for t in p["traits"]] == ["Founder", "In Hanoi", "Phd"]
    assert p["traits"][-1]["how_sure"] == "public record"


def test_people_like_someone_found_leave_that_person_out(asked: list[Any]) -> None:
    (p,) = chat.search_people("founders in Hanoi")["people"]
    chat.search_people("founders in Hanoi", like=p["id"], exclude=["Minh Sample"])
    assert asked[-1][1] == {
        "like": "Founder, Example Tools, Hanoi", "exclude": ["Minh Sample", "Lan Example"],
    }  # fmt: skip


def test_someone_private_cannot_be_described_as_the_example(asked: list[Any]) -> None:
    found = chat.search_people("people in Hanoi", like="my ex-partner Minh Sample")
    assert (found["declined"], found["people"], asked) == ("Private.", [], [])


@pytest.mark.parametrize("description", ["", "   ", "x" * 2001])
def test_a_description_must_be_usable(asked: list[Any], description: str) -> None:
    with pytest.raises(ValueError, match="Describe"):
        chat.search_people(description)
    assert asked == []


def test_only_recent_people_are_remembered(
    asked: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chat, "MAX_REMEMBERED", 1)
    (first,) = chat.search_people("a")["people"]
    (second,) = chat.search_people("b")["people"]
    chat.person_content(second["id"])
    with pytest.raises(ValueError, match="Search again"):
        chat.person_content(first["id"])


def test_a_phone_link_given_as_a_website_is_not_repeated(asked: list[Any]) -> None:
    (note,) = chat.person_content("Lan Example", website="zalo.me/0900000000")["notes"]
    assert "0900" not in note and "not used" in note


def test_a_work_email_is_shown_only_when_there_is_one(
    asked: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    (p,) = chat.search_people("founders in Hanoi")["people"]
    assert "work_email" not in p and "work_email" not in chat.person_content(p["id"])
    known = {"address": "lan@example.org", "page": "https://example.org/team/lan"}
    monkeypatch.setitem(LAN, "work_email", known)
    (p,) = chat.search_people("founders in Hanoi")["people"]
    assert p["work_email"] == known
    assert chat.person_content(p["id"])["work_email"] == known


def test_their_page_at_work_is_given_only_when_there_is_one(
    asked: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    (p,) = chat.search_people("founders in Hanoi")["people"]
    assert "work_page" not in chat.person_content(p["id"])
    monkeypatch.setitem(LAN, "work_page", "https://example.org/team/lan")
    (p,) = chat.search_people("founders in Hanoi")["people"]
    assert chat.person_content(p["id"])["work_page"] == "https://example.org/team/lan"


@pytest.mark.parametrize("status", ["partial", "mismatch"])
def test_only_a_met_trait_says_quote_found(status: str) -> None:
    # The second check looks at met traits only, so the others may not borrow its words.
    trait = {"label": "Based in Hanoi", "status": status, "check": "checked",
             "evidence": "based in Hanoi", "source_url": "https://example.org"}  # fmt: skip
    assert chat._trait(trait)["how_sure"] == chat.HOW_SURE["page"]
    assert chat._trait(trait | {"status": "met"})["how_sure"] == "quote found"
