"""The work email a person publishes so that others can write to them, and no other address.

It counts on their own site, on a page about them at the organization the address belongs to, or on
the corresponding-author line of a paper. The page must offer it for contact and must not ask people
to stay away. An address written to be unreadable for programs is left alone. The result is shown
with its page and never saved (D28).
"""

from __future__ import annotations

import re
from dataclasses import replace
from urllib.parse import unquote, urlsplit

from core.evidence import (
    HOSTED_SITES,
    Page,
    handle_matches,
    is_about,
    is_own_site,
    names_person,
    names_someone_with,
)
from core.links import hrefs, on_host
from core.resolve import fold, name_in_text

_ADDRESS = re.compile(r"(?<![\w.+-])([\w.+-]+)@((?:[\w-]+\.)+[a-z]{2,})\b", re.IGNORECASE)
_PRIVATE = re.compile(
    r"(?:gmail|googlemail|yahoo|ymail|hotmail|outlook|live|msn|icloud|me|aol|gmx|proton|protonmail|"
    r"zoho|qq|163)\.[a-z.]+",
    re.IGNORECASE,
)
_INVITES = re.compile(
    r"e-?mail|contact|reach|get in touch|write to|inquir|enquir|correspond|li\u00ean h\u1ec7"
    r"|h\u1ee3p t\u00e1c",
    re.IGNORECASE,
)
_FOR_WORK = re.compile(
    r"\bwork\b|business|professional|booking|inquir|enquir|h\u1ee3p t\u00e1c|c\u00f4ng vi\u1ec7c",
    re.IGNORECASE,
)
_CORRESPONDING = re.compile(r"correspond", re.IGNORECASE)
_REFUSES = re.compile(
    r"\b(?:do not|don['\u2019]t|never)\s+(?!hesitate|be shy|worry)(?:\w+\s+){0,5}"
    r"(?:contact|e-?mail|write|message|spam)"
    r"|\bno spam\b|\bunsolicited\b"
    r"|\bno\s+(?:unsolicited|cold|sales|recruit\w*)\b|\bnot accept\w*\s+(?:unsolicited|cold)\b"
    r"|(?:kh\u00f4ng|\u0111\u1eebng)\s+(?!ng\u1ea7n|ng\u1ea1i)(?:\w+\s+){0,2}"
    r"(?:li\u00ean h\u1ec7|g\u1eedi (?:e-?mail|th\u01b0)|nh\u1eafn tin|spam)",
    re.IGNORECASE,
)
# Inboxes that mean the site's owner. Any other name at their domain may be a colleague.
_OWNER = frozenset({"hello", "hi", "hey", "contact", "me", "mail", "email", "info", "work"})
_GENERIC_ENDINGS = frozenset({"ac", "co", "com", "edu", "gov", "net", "org"})  # as in "edu.vn"
# Words that label an address without saying whose it is.
_LABELS = frozenset(
    {
        "e",
        "mail",
        "email",
        "contact",
        "address",
        "office",
        "room",
        "phone",
        "tel",
        "work",
        "at",
        "or",
    }
)
_MIDDLE_INITIAL = re.compile(r"(?<=[^\W\d_] )[A-Z]\.? +(?=[^\W\d_])")
MIN_LOCAL = 3
AROUND = 4  # lines


def without_initials(page: Page) -> Page:
    """Staff pages write "Lan T. Example" for the person everyone else calls Lan Example."""
    title, text = (_MIDDLE_INITIAL.sub("", x) for x in (page.title, page.text))
    return replace(page, title=title, text=text)


def _organization(host: str) -> str:
    """The part of a host its owner registered: "example.edu" for "psych.example.edu"."""
    labels = host.lower().rstrip(".").split(".")
    size = 3 if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in _GENERIC_ENDINGS else 2
    return ".".join(labels[-size:])


def _is_their_address(name: str, local: str) -> bool:
    """Made of this name: "lan.example", "lexample", or initials with a number, as schools use."""
    tokens = [t for t in fold(name).split() if t.isalpha()]
    letters = re.sub(r"[^a-z]", "", fold(local))
    if len(local) < MIN_LOCAL or not letters:
        return False

    def initials(rest: str, left: list[str]) -> bool:
        if not rest:
            return True
        at = next((i for i, t in enumerate(left) if t[0] == rest[0]), None)
        return at is not None and initials(rest[1:], left[:at] + left[at + 1 :])

    if re.fullmatch(r"[a-z]{2,4}\d{1,6}", local.lower()):
        return initials(letters, tokens)
    return handle_matches(local, name) or any(
        len(t) >= MIN_LOCAL - 1
        and t in letters
        and initials(letters.replace(t, "", 1), tokens[:i] + tokens[i + 1 :])
        for i, t in enumerate(tokens)
    )


def _may_be_another(name: str, local: str, words: str, around: str) -> bool:
    """The address fits this name, and it could as well be someone else's, or a course's."""
    before, _, line = _ADDRESS.sub("", words).rpartition("\n")
    near = line if re.search(r"[^\W\d_]", line) else before
    letters = re.sub(r"[^a-z]", "", fold(local))
    parts = [t for t in fold(name).split() if len(t) >= MIN_LOCAL - 1 and t in letters]
    if not parts:  # initials and a number, which is also how a course is named
        said = re.findall(r"[^\W\d_]+", near.lower())
        return not name_in_text(name, near) and (not said or not _LABELS.issuperset(said))
    if len(parts) > 1 or names_someone_with(parts[0], name, near):
        return len(parts) == 1
    return not name_in_text(name, near) and names_someone_with(parts[0], name, around)


def _offered(page: Page) -> list[tuple[str, str, str]]:
    """Each address offered for contact, with the words that offer it and the lines around it."""
    lines = page.text.split("\n")
    out = []
    for i, line in enumerate(lines):
        words = "\n".join(["", *lines][i : i + 2])
        if _INVITES.search(_ADDRESS.sub("", words)):
            around = "\n".join(lines[max(0, i - AROUND) : i + AROUND])
            out += [(m[0], words, around) for m in _ADDRESS.finditer(line)]
    for href in hrefs(page.html):
        if not href.lower().startswith("mailto:"):
            continue
        m = _ADDRESS.fullmatch(unquote(href[len("mailto:") :].split("?")[0]).strip())
        if m and m[0] not in [address for address, _, _ in out]:
            out.append((m[0], "", page.text))  # a link alone does not say whose address it is
    return out


def work_email(name: str, page: Page | None) -> str:
    """The address this page gives for writing to this person at work, or nothing."""
    if page is None or on_host(page.url, ("github.com",)) or _REFUSES.search(page.text):
        return ""
    page = without_initials(page)
    if names_person(name, page) != "checked":
        return ""
    # A site on a shared platform is not at an address of its own.
    host = (
        "" if on_host(page.url, HOSTED_SITES) else _organization(urlsplit(page.url).hostname or "")
    )
    own, about = is_own_site(name, page), is_about(name, page)
    for address, words, around in _offered(page):
        local, _, domain = address.partition("@")
        theirs = _is_their_address(name, local) and not _may_be_another(name, local, words, around)
        here = _organization(domain) == host
        if _PRIVATE.fullmatch(domain) and not _FOR_WORK.search(words):
            continue
        if own:
            fits = theirs or (here and local.lower() in _OWNER)
        elif about:
            fits = theirs and here
        else:
            fits = theirs and _CORRESPONDING.search(words) is not None
        if fits:
            return address
    return ""
