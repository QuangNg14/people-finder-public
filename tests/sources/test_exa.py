from __future__ import annotations

import json

import httpx
import pytest
import respx

from core.http import HttpClient, SourceError
from core.models import SourceName, SourceQuery
from core.sources import SOURCES
from core.sources.exa import FREE_API, Exa, free_search
from tests.conftest import load


@respx.mock
def test_missing_key_reports_unavailable_without_a_call() -> None:
    route = respx.post("https://api.exa.ai/search")
    outcome = SOURCES[SourceName.EXA].run(SourceQuery(person="Geoffrey Hinton", description=None))
    assert outcome.status == "missing_key" and "EXA_API_KEY" in outcome.detail
    assert outcome.hits == [] and route.call_count == 0


@respx.mock
def test_people_category_maps_structured_entity(all_keys: None) -> None:
    route = respx.post("https://api.exa.ai/search").mock(
        return_value=httpx.Response(200, json=load("exa_people.json"))
    )
    hits = SOURCES[SourceName.EXA].search(
        SourceQuery(person="Geoffrey Hinton", description=None, org="University of Toronto")
    )
    body = json.loads(route.calls.last.request.content)
    assert body["category"] == "people" and "University of Toronto" in body["query"]
    assert route.calls.last.request.headers["x-api-key"] == "test-value"
    assert len(hits) == 2
    p = hits[0].payload
    assert p["name"] == "Geoffrey Hinton" and p["location"].startswith("Toronto")
    assert p["work_history"] and p["current_roles"] == [
        "Professor Emeritus at University of Toronto"
    ]
    assert p["research"]["hIndex"] == 190
    assert "University of Toronto" in p["orgs"]


@respx.mock
def test_news_fallback(all_keys: None) -> None:
    route = respx.post("https://api.exa.ai/search").mock(
        return_value=httpx.Response(200, json=load("exa_news.json"))
    )
    source = SOURCES[SourceName.EXA]
    assert isinstance(source, Exa)
    hits = source.search_news(SourceQuery(person="Geoffrey Hinton", description=None))
    assert json.loads(route.calls.last.request.content)["category"] == "news"
    assert hits[0].kind == "article" and hits[0].url == "https://news.example.com/hinton-award"


def _free(text: str, **result: object) -> httpx.Response:
    data = {"jsonrpc": "2.0", "result": {"content": [{"type": "text", "text": text}]} | result}
    return httpx.Response(200, text=f"event: message\ndata: {json.dumps(data)}\n\n")


@respx.mock
def test_the_free_search_needs_no_key_and_keeps_nothing(http: HttpClient) -> None:
    lan, team = "https://www.linkedin.com/in/lan-example", "https://example.org/team"
    text = (
        f"Title: Lan\nURL: {lan}\nFounder\n\n---\n\nnotes\n\n---\n\nTitle: Team\nURL: {team}\nLan"
    )
    route = respx.post(FREE_API).mock(return_value=_free(text))
    found = free_search("founders in Hanoi", 5)
    assert [url for url, _ in found] == [lan, team] and "notes" in found[0][1]
    sent = json.loads(route.calls.last.request.content)["params"]
    assert sent["arguments"] == {"query": "founders in Hanoi", "numResults": 5}
    assert "x-api-key" not in route.calls.last.request.headers
    free_search("founders in Hanoi", 5)
    assert route.call_count == 2  # people's profiles are read, not kept


@respx.mock
def test_the_free_search_uses_a_key_when_there_is_one(all_keys: None) -> None:
    route = respx.post(FREE_API).mock(return_value=_free("Title: A\nURL: https://a.example/1"))
    free_search("x")
    assert route.calls.last.request.headers["x-api-key"] == "test-value"


@respx.mock
@pytest.mark.parametrize(
    "answer", [_free("You've hit the limit", isError=True), httpx.Response(200, text="busy")]
)
def test_a_refused_free_search_is_a_failure_not_an_empty_answer(answer: httpx.Response) -> None:
    respx.post(FREE_API).mock(return_value=answer)
    with pytest.raises(SourceError):
        free_search("x")


@respx.mock
@pytest.mark.parametrize("mark", ["\u2028", "\u0085"])
def test_an_unusual_line_break_does_not_lose_the_answer(mark: str) -> None:
    text = f"Title: A\nURL: https://a.example/1\nLan{mark}Example"
    data = json.dumps({"result": {"content": [{"text": text}]}}, ensure_ascii=False)
    respx.post(FREE_API).mock(return_value=httpx.Response(200, text=f"data: {data}\n\n"))
    assert [url for url, _ in free_search("x")] == ["https://a.example/1"]


@respx.mock
def test_a_busy_free_search_is_asked_only_once(http: HttpClient) -> None:
    route = respx.post(FREE_API).mock(return_value=httpx.Response(429))
    with pytest.raises(SourceError):
        free_search("x")
    assert route.call_count == 1
