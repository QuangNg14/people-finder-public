from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx
import pytest
import respx

from core.cache import STALE_GRACE, Cache
from core.http import HttpClient, SourceError
from core.page import _link, _text

URL = "https://api.example.com/users/ann"


def _expired_long_ago(cache: Cache, key: str) -> None:
    cache.put(key, "demo", b"{}", 200, ttl_seconds=-STALE_GRACE - 60)


def test_reopening_the_cache_deletes_long_expired_entries(tmp_path: Path) -> None:
    path = tmp_path / "cache" / "http.sqlite"
    first = Cache(path)
    _expired_long_ago(first, "old")
    first.put("recent", "demo", b"{}", 200, ttl_seconds=-60)
    first.close()

    second = Cache(path)
    assert second.get("old", allow_stale=True) is None
    assert second.get("recent", allow_stale=True) is not None
    second.close()


def test_a_long_running_process_purges_on_write(monkeypatch: pytest.MonkeyPatch) -> None:
    cache = Cache()
    _expired_long_ago(cache, "old")
    later = time.monotonic() + 3601
    monkeypatch.setattr("core.cache.time.monotonic", lambda: later)
    cache.put("new", "demo", b"{}", 200, ttl_seconds=60)
    assert cache.get("old", allow_stale=True) is None
    assert cache.get("new") is not None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_cache_file_is_private_to_the_user(tmp_path: Path) -> None:
    path = tmp_path / "cache" / "http.sqlite"
    Cache(path).close()
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


@respx.mock
def test_contact_fields_are_dropped_before_caching(http: HttpClient) -> None:
    body = {"login": "ann", "email": "ann@example.com", "plans": [{"Phone": "1", "name": "é"}]}
    respx.get(URL).mock(return_value=httpx.Response(200, json=body))
    expected = {"login": "ann", "plans": [{"name": "é"}]}
    assert http.get("demo", URL).json() == expected
    cached = http.get("demo", URL)
    assert cached.from_cache and cached.json() == expected


@respx.mock
def test_a_cut_off_emoji_does_not_break_dropping_contact_fields(http: HttpClient) -> None:
    body = b'{"email": "ann@example.com", "bio": "hi \\ud83d"}'
    respx.get(URL).mock(return_value=httpx.Response(200, content=body))
    assert http.get("demo", URL).json() == {"bio": "hi \ud83d"}


@respx.mock
def test_retry_after_is_honored_and_long_waits_give_up() -> None:
    sleeps: list[float] = []
    client = HttpClient(Cache(), backoff_base=0.5, rate_limits={}, sleep=sleeps.append)
    route = respx.get(URL).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, json=[]),
            httpx.Response(429, headers={"Retry-After": "3600"}),
        ]
    )
    assert client.get("demo", URL).json() == []
    assert sleeps == [7.0]
    with pytest.raises(SourceError):
        client.get("demo", URL, params={"q": "other"})
    assert sleeps == [7.0] and route.call_count == 3


def test_page_text_cannot_inject_html_or_script_links() -> None:
    assert "<" not in _text("<img src=x onerror=alert(1)>")
    assert _link("click", "javascript:alert(1)") == "click"
