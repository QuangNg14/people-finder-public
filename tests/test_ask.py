"""The headless Claude call and the checks on what it returns. Every person is invented."""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

import pytest

from core.ask import (
    ClaudeError,
    check_evidence,
    run_claude,
    scrub,
    web_content,
    web_people,
)
from core.links import Page


def _fake(monkeypatch: pytest.MonkeyPatch, stdout: str, code: int = 0) -> list[Any]:
    calls: list[Any] = []

    def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, code, stdout, "")

    monkeypatch.setattr(shutil, "which", lambda _: "/bin/claude")
    monkeypatch.setattr(subprocess, "run", run)
    return calls


def _stream(*events: dict[str, Any], **result: Any) -> str:
    done = {"type": "result", "is_error": False, "structured_output": {}} | result
    return "\n".join(json.dumps(e) for e in ({"type": "system"}, *events, done))


def _tool(name: str, answer: str, error: bool = False, **given: Any) -> list[dict[str, Any]]:
    use = {"type": "tool_use", "id": "t1", "name": name, "input": given}
    back = {"type": "tool_result", "tool_use_id": "t1", "content": answer, "is_error": error}
    return [
        {"type": "assistant", "message": {"content": [use]}},
        {"type": "user", "message": {"content": [back]}},
    ]


def test_claude_gets_web_tools_only_and_never_social_networks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _fake(monkeypatch, _stream(structured_output={"a": 1}))
    assert run_claude("find --people", {}, model="sonnet", web=True)[0] == {"a": 1}
    cmd, kw = calls[0]
    assert cmd[cmd.index("--tools") + 1] == "WebSearch,WebFetch"
    assert {"--safe-mode", "--strict-mcp-config", "--no-session-persistence"} <= set(cmd)
    blocked = cmd[cmd.index("--disallowedTools") + 1]
    for host in ("linkedin.com", "facebook.com", "instagram.com", "threads.net", "x.com"):
        assert f"WebFetch(domain:{host})" in blocked
    assert kw["input"] == "find --people" and "find --people" not in cmd


def test_failures_say_what_went_wrong(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake(monkeypatch, _stream(is_error=True, result="Not logged in"), 1)
    with pytest.raises(ClaudeError, match="Not logged in"):
        run_claude("x", {}, model="haiku")
    _fake(monkeypatch, "not json", 1)
    with pytest.raises(ClaudeError):
        run_claude("x", {}, model="haiku")
    monkeypatch.setattr(shutil, "which", lambda _: None)
    with pytest.raises(ClaudeError, match="not installed"):
        run_claude("x", {}, model="haiku")


def _trait(url: str) -> dict[str, Any]:
    return {"trait": 1, "status": "met", "quote": "a founder", "source_url": url}


def test_links_claude_never_saw_are_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    results = """Links: [{"title":"Lan","url":"https://vn.linkedin.com/in/lan-example"},
      {"title":"Team","url":"https://example.org/team/"}] See also x.com/lanexample."""
    person = {
        "name": "Lan Example",
        "aliases": [],
        "headline": "",
        "location": "",
        "website": "https://guessed.example",
        "note": "",
        "profiles": [
            "https://www.linkedin.com/in/lan-example",
            "https://x.com/lanexample",
            "https://www.instagram.com/lan.guess",
        ],
        "traits": [_trait("https://www.example.org/team"), _trait("https://example.org/guess")],
    }
    _fake(
        monkeypatch,
        _stream(*_tool("WebSearch", results), structured_output={"people": [person]}),
    )
    (found,) = web_people("x", ["Founder"])
    assert found["profiles"] == person["profiles"][:2]
    assert found["traits"] == [_trait("https://www.example.org/team")]
    assert found["website"] == ""


def test_a_page_claude_opened_counts_as_seen_unless_it_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item = {"kind": "talk", "title": "T", "url": "https://conf.example/talk", "date": ""}
    answer = {"website": "", "profiles": [], "items": [item]}
    for failed, kept in ((False, [item]), (True, [])):
        events = _tool("WebFetch", "text", failed, url=item["url"])
        _fake(monkeypatch, _stream(*events, structured_output=answer))
        assert web_content("Lan Example", "", "")["items"] == kept


def _page(text: str, title: str = "Team") -> Page:
    return Page("https://example.org/team", title, text, "")


FILLER = "Nothing to see in this sentence, it only makes the page long enough. " * 40


def test_a_quote_beside_the_name_is_checked() -> None:
    page = _page("Lan Example is co-founder of Example Tools in Hanoi.")
    assert check_evidence("Lan Example", "co-founder of Example Tools", page) == "checked"


def test_a_quote_about_someone_else_on_the_same_page_is_not() -> None:
    page = _page("Lan Example, designer. " + FILLER + "Minh Sample, co-founder of Example Tools")
    assert check_evidence("Lan Example", "co-founder of Example Tools", page) == "open"


def test_a_page_about_the_person_can_be_long() -> None:
    page = _page("About. " + FILLER + "She founded Example Tools.", title="Lan Example")
    assert check_evidence("Lan Example", "founded Example Tools", page) == "checked"


def test_a_page_that_never_names_the_person_is_not_evidence() -> None:
    assert check_evidence("Lan Example", "a founder", _page(FILLER + "a founder")) == "absent"


def test_unreadable_pages_are_left_for_the_user_to_open() -> None:
    assert check_evidence("Lan Example", "a founder", None) == "open"
    assert check_evidence("Lan Example", "a founder", _page("Enable JavaScript")) == "open"


def test_an_empty_quote_proves_nothing() -> None:
    page = _page("Lan Example " + FILLER)
    assert check_evidence("Lan Example", "", page) == "open"


def test_contact_details_are_removed_but_years_stay() -> None:
    text = scrub("Lan, lan@example.org, +84 900 000 000, worked there 2015 - 2019")
    assert "@" not in text and "900" not in text and "2015 - 2019" in text


def test_family_name_first_is_the_same_name() -> None:
    page = _page("Nguyen Thi Lan la dong sang lap cua Example Tools. " + FILLER)
    assert check_evidence("Lan Nguyen", "dong sang lap cua Example Tools", page) == "open"
    page = _page("Nguyễn Lan là đồng sáng lập của Example Tools. " + FILLER)
    assert check_evidence("Lan Nguyen", "đồng sáng lập của Example Tools", page) == "checked"


def test_a_single_name_is_too_common_to_rule_in_or_out() -> None:
    assert check_evidence("Lan", "a founder", _page(FILLER + "a founder")) == "open"


def test_a_page_that_only_uses_a_nickname_is_left_to_check() -> None:
    page = _page("runi is co-host of Example Cast. " + FILLER)
    assert check_evidence("Lan Example", "co-host of Example Cast", page) == "absent"
    assert check_evidence("Lan Example", "co-host of Example Cast", page, ["runi"]) == "open"
    assert check_evidence("Lan Example", "a founder", _page(FILLER + "prunings"), ["runi"]) == (
        "absent"
    )
