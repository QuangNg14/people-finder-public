"""The local page's server: what it serves, and who it refuses."""

from __future__ import annotations

import http.client
import json
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest

from core import server
from core.ask import ClaudeError


@pytest.fixture
def port(monkeypatch: pytest.MonkeyPatch) -> Iterator[int]:
    def search(description: str, **kw: Any) -> dict[str, Any]:
        kw["progress"]("Reading")
        if description == "boom":
            raise ClaudeError("Claude could not finish: signed out")
        if description == "bug":
            raise KeyError("secret detail")
        if description == "emoji":
            return {"people": [], "text": "cut \ud83d"}
        return {"people": [], "description": description, "exclude": list(kw["exclude"])}

    monkeypatch.setattr(server, "search", search)
    monkeypatch.setattr(server, "profile", lambda person, progress: {"name": person["name"]})
    httpd = server.make_server(0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def _call(
    port: int, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    sent = {"Content-Type": "application/json"} if body is not None else {}
    conn.request(method, path, None if body is None else json.dumps(body), sent | (headers or {}))
    resp = conn.getresponse()
    out = resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
    conn.close()
    return out


def _finish(port: int, path: str, body: Any) -> dict[str, Any]:
    status, _, raw = _call(port, "POST", path, body)
    assert status == 202
    for _ in range(100):
        _, _, state = _call(port, "GET", f"/api/jobs/{json.loads(raw)['job']}")
        job: dict[str, Any] = json.loads(state)
        if job["state"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("job never finished")


def test_the_page_loads_with_a_strict_content_policy(port: int) -> None:
    status, headers, body = _call(port, "GET", "/")
    assert status == 200 and b"<title>" in body
    assert "default-src 'none'" in headers["content-security-policy"]
    assert headers["referrer-policy"] == "no-referrer"


def test_a_search_runs_as_a_job(port: int) -> None:
    job = _finish(port, "/api/search", {"description": "founders", "exclude": ["Lan Example"]})
    assert job["state"] == "done" and job["result"]["exclude"] == ["Lan Example"]


def test_a_profile_runs_as_a_job(port: int) -> None:
    job = _finish(port, "/api/profile", {"person": {"name": "Lan Example"}})
    assert job["result"] == {"name": "Lan Example"}


def test_known_failures_are_explained_and_unknown_ones_are_not_leaked(port: int) -> None:
    assert "signed out" in _finish(port, "/api/search", {"description": "boom"})["error"]
    failed = _finish(port, "/api/search", {"description": "bug"})
    assert failed["state"] == "failed" and "secret detail" not in failed["error"]


def test_a_cut_off_emoji_does_not_lose_the_result(port: int) -> None:
    assert _finish(port, "/api/search", {"description": "emoji"})["state"] == "done"


def test_stopping_drops_searches_that_have_not_started() -> None:
    jobs, gate, ran = server.Jobs(), threading.Event(), []

    def work(_: Any) -> dict[str, Any]:
        gate.wait(5)
        ran.append(1)
        return {}

    for _ in range(server.WORKERS + 3):
        jobs.start(work)
    threading.Timer(0.1, gate.set).start()
    jobs.close()
    assert len(ran) == server.WORKERS


def test_other_sites_cannot_use_the_server(port: int) -> None:
    body = {"description": "x"}
    assert _call(port, "GET", "/", headers={"Host": "evil.example"})[0] == 403
    assert _call(port, "POST", "/api/search", body, {"Origin": "https://evil.example"})[0] == 403
    assert _call(port, "POST", "/api/search", body, {"Content-Type": "text/plain"})[0] == 415


@pytest.mark.parametrize(
    "body", [{}, {"description": "  "}, {"description": 5}, {"description": "x" * 2001}, [], "x"]
)
def test_bad_searches_are_refused(port: int, body: Any) -> None:
    assert _call(port, "POST", "/api/search", body)[0] == 400


def test_a_broken_request_still_gets_an_answer(port: int) -> None:
    deep = "[" * 90_000
    for length, body in (("abc", "{}"), ("-5", "{}"), (str(len(deep)), deep)):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        sent = {"Content-Type": "application/json", "Content-Length": length}
        conn.request("POST", "/api/search", body, sent)
        assert conn.getresponse().status == 400


def test_a_profile_needs_a_name(port: int) -> None:
    assert _call(port, "POST", "/api/profile", {"person": {}})[0] == 400


def test_unknown_paths_and_jobs_are_not_found(port: int) -> None:
    assert _call(port, "GET", "/api/jobs/nope")[0] == 404
    assert _call(port, "GET", "/../pyproject.toml")[0] == 404
