"""Links a person publishes about themselves. Every person and page here is invented."""

from __future__ import annotations

import socket
from typing import Any

import httpx
import pytest
import respx

from core.links import Link, collect_links, fetch_page, own_links, profile_link


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, *_: Any, **__: Any) -> list[Any]:
        ip = "127.0.0.1" if host in ("localhost", "inside.example") else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)


@pytest.mark.parametrize(
    ("url", "platform", "handle"),
    [
        ("https://www.linkedin.com/in/lan-example/", "linkedin", "lan-example"),
        ("https://vn.linkedin.com/in/lan-example?trk=x", "linkedin", "lan-example"),
        ("https://www.facebook.com/lan.example", "facebook", "lan.example"),
        ("https://facebook.com/profile.php?id=100001", "facebook", "100001"),
        ("https://instagram.com/lan.example/", "instagram", "lan.example"),
        ("https://www.threads.net/@lan.example", "threads", "lan.example"),
        ("https://www.threads.com/@lan.example", "threads", "lan.example"),
        ("https://twitter.com/lanexample", "x", "lanexample"),
        ("https://x.com/lanexample", "x", "lanexample"),
        ("https://www.youtube.com/@LanExample", "youtube", "LanExample"),
        ("https://www.youtube.com/channel/UC123", "youtube", "UC123"),
        ("https://www.tiktok.com/@lanexample", "tiktok", "lanexample"),
        ("https://github.com/lanexample", "github", "lanexample"),
        ("https://podcasts.apple.com/us/podcast/lan-talks/id123", "podcast", "id123"),
        ("https://open.spotify.com/show/abc", "podcast", "abc"),
    ],
)
def test_profile_urls_are_recognised(url: str, platform: str, handle: str) -> None:
    found = profile_link(url)
    assert found is not None and (found.platform, found.handle) == (platform, handle)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.linkedin.com/company/example",
        "https://www.linkedin.com/shareArticle?url=x",
        "https://www.facebook.com/sharer/sharer.php?u=x",
        "https://www.facebook.com/groups/123",
        "https://www.instagram.com/p/abc/",
        "https://www.threads.net/@lan/post/1",
        "https://twitter.com/intent/tweet?text=x",
        "https://twitter.com/lan/status/1",
        "https://www.youtube.com/watch?v=abc",
        "https://github.com/lan/repo",
        "https://github.com/features",
        "https://notlinkedin.com/in/lan",
        "javascript:alert(1)",
        "mailto:lan@example.org",
    ],
)
def test_posts_shares_and_lookalikes_are_not_profiles(url: str) -> None:
    assert profile_link(url) is None


def test_a_zalo_link_never_exposes_the_number() -> None:
    html = '<a href="https://zalo.me/0900000000">Zalo</a>'
    (found,) = own_links(html, "https://lan.example.org", "Lan Example")
    assert found.platform == "zalo" and found.url == "https://lan.example.org"
    assert "0900000000" not in repr(found)


def test_only_links_that_look_like_the_owner_are_theirs() -> None:
    html = """
      <a rel="me" href="https://www.instagram.com/coffee.and.code">ig</a>
      <a href="https://www.linkedin.com/in/lan-example">in</a>
      <a href="https://www.linkedin.com/in/some-colleague">friend</a>
      <a href="https://twitter.com/friend_one">a</a>
      <a href="https://twitter.com/friend_two">b</a>
      <a href="https://www.facebook.com/examplecorp">company page</a>
    """
    found = {x.platform: x for x in own_links(html, "https://lan.example.org", "Lan Example")}
    assert found["instagram"].basis == "own"
    assert found["linkedin"].handle == "lan-example" and found["linkedin"].basis == "own"
    assert "x" not in found  # two different accounts: cannot tell whose
    assert found["facebook"].basis == "site"  # the only one, but nothing says it is personal


def test_a_shared_surname_is_not_enough_to_claim_an_account() -> None:
    html = """<a href="https://x.com/minhnguyen">a</a><a href="https://x.com/huongnguyen">b</a>"""
    assert own_links(html, "https://lan.example.org", "Lan Nguyen") == []


def test_pages_on_this_machine_or_network_are_never_fetched() -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, html="<p>secret</p>"))
        assert fetch_page("http://localhost:8765/") is None
        assert fetch_page("https://inside.example/") is None
        assert fetch_page("file:///etc/passwd") is None
        assert not route.called


def test_a_redirect_into_the_local_network_is_refused() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get("https://lan.example.org/").mock(
            return_value=httpx.Response(302, headers={"Location": "https://inside.example/"})
        )
        inside = router.get("https://inside.example/").mock(return_value=httpx.Response(200))
        assert fetch_page("https://lan.example.org/") is None
        assert not inside.called


def test_social_networks_are_never_fetched() -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, html="x"))
        for url in (
            "https://www.linkedin.com/in/lan",
            "https://vn.linkedin.com/in/lan",
            "https://facebook.com/lan",
            "https://www.instagram.com/lan",
            "https://www.threads.net/@lan",
            "https://x.com/lan",
        ):
            assert fetch_page(url) is None
        assert not route.called


SITE = "https://lan.example.org/"


def _mock(router: respx.MockRouter, site_html: str, blog: str, accounts: list[Any]) -> None:
    router.get(SITE).mock(return_value=httpx.Response(200, html=site_html))
    router.get("https://api.github.com/users/lanexample").mock(
        return_value=httpx.Response(
            200,
            json={
                "login": "lanexample",
                "html_url": "https://github.com/lanexample",
                "name": "Lan Example",
                "blog": blog,
            },
        )
    )
    router.get("https://api.github.com/users/lanexample/social_accounts").mock(
        return_value=httpx.Response(200, json=accounts)
    )


def test_github_accounts_count_as_theirs_once_the_site_and_github_agree() -> None:
    accounts = [{"provider": "instagram", "url": "https://www.instagram.com/lan.codes"}]
    with respx.mock(assert_all_called=False) as router:
        _mock(router, "<title>Lan Example</title>", SITE, accounts)
        found = collect_links("Lan Example", SITE, ["https://github.com/lanexample"])
    by = {x.platform: x for x in found}
    assert by["instagram"].basis == "own" and by["github"].basis == "own"


def test_github_found_by_search_alone_stays_unconfirmed() -> None:
    accounts = [{"provider": "instagram", "url": "https://www.instagram.com/lan.codes"}]
    with respx.mock(assert_all_called=False) as router:
        _mock(router, "<title>Lan Example</title>", "https://other.example.net", accounts)
        found = collect_links("Lan Example", None, ["https://github.com/lanexample"])
    assert {x.basis for x in found} == {"search"}


def test_a_site_that_never_names_the_person_contributes_nothing() -> None:
    html = '<title>Shop</title><p>Buy shoes</p><a rel="me" href="https://x.com/shoes">x</a>'
    with respx.mock(assert_all_called=False) as router:
        router.get(SITE).mock(return_value=httpx.Response(200, html=html))
        assert collect_links("Lan Example", SITE, []) == []


def test_a_link_page_on_their_site_is_followed_once() -> None:
    hub = "https://linktr.ee/lanexample"
    with respx.mock(assert_all_called=False) as router:
        router.get(SITE).mock(
            return_value=httpx.Response(200, html=f'<p>Lan Example</p><a href="{hub}">all</a>')
        )
        router.get(hub).mock(
            return_value=httpx.Response(200, html='<a href="https://www.threads.net/@lan.x">t</a>')
        )
        found = collect_links("Lan Example", SITE, [])
    assert [(x.platform, x.basis, x.found_on) for x in found] == [("threads", "own", hub)]


def test_the_strongest_basis_wins_for_the_same_account() -> None:
    html = '<p>Lan Example</p><a rel="me" href="https://www.linkedin.com/in/lan-example">in</a>'
    with respx.mock(assert_all_called=False) as router:
        router.get(SITE).mock(return_value=httpx.Response(200, html=html))
        found = collect_links("Lan Example", SITE, ["https://vn.linkedin.com/in/lan-example"])
    assert found == [
        Link("linkedin", "https://www.linkedin.com/in/lan-example", "lan-example", "own", SITE)
    ]


def test_a_guess_is_not_shown_beside_the_account_they_list() -> None:
    html = '<p>Lan Example</p><a rel="me" href="https://www.youtube.com/@lanexample">yt</a>'
    with respx.mock(assert_all_called=False) as router:
        router.get(SITE).mock(return_value=httpx.Response(200, html=html))
        found = collect_links(
            "Lan Example", SITE, ["https://www.youtube.com/@lanexmaple", "https://x.com/lanex"]
        )
    assert [(x.platform, x.handle) for x in found] == [("youtube", "lanexample"), ("x", "lanex")]
