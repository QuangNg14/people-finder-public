"""Whether a web page really says something about this person, and not about someone near them.

The rules lean towards doubt: a wrong match is worse than asking the reader to look (D15). Names
that touch another capitalised word may be a longer, different name ("Nguyen Lan" inside "Nguyen Lan
Huong"), and a quote belongs to the nearest name, so another name in between breaks the link.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import unquote, urlsplit

from core.resolve import fold

Check = Literal["checked", "open", "absent"]

NEAR_WORDS = 120
MIN_QUOTE_WORDS = 3
MIN_PAGE_TEXT = 200  # less than this is a script-only or blocked page
MIN_HANDLE = 5

# Words that stand beside a name without being part of it. "Anh" and "Chi" are forms of address
# before a Vietnamese name but given names after one, so the two sides differ.
_ROLES = frozenset(
    {
        "ceo", "cto", "coo", "cfo", "cpo", "vp", "svp", "co", "founder", "cofounder", "dr", "mr",
        "mrs", "ms", "prof", "professor", "host", "speaker", "author", "engineer", "developer",
        "designer", "director", "manager", "president", "chairman", "head", "lead", "and", "is",
    }
)  # fmt: skip
_BEFORE = _ROLES | frozenset(
    {
        "by", "with", "meet", "about", "hi", "hello", "hey", "i", "im", "am", "from", "the", "a",
        "our", "guest", "featuring", "feat", "ft", "interview", "ong", "ba", "anh", "chi",
    }
)  # fmt: skip
_OWN_PAGE = frozenset(
    {
        "s", "blog", "weblog", "website", "site", "homepage", "home", "page", "portfolio",
        "profile", "cv", "resume", "official",
    }
)  # fmt: skip
_FILLERS = frozenset({"thi", "van"})  # middle names shared by millions
_SEGMENTS = re.compile(r"\s*[|\u00b7\u2022\u2014\u2013:()\[\]]\s*|\s+-\s+")

_EMAIL = re.compile(r"[\w.+-]+(?:@|\s?[\[(]at[\])]\s?)[\w-]+(?:\.[\w-]+)+", re.IGNORECASE)
_DIGITS = re.compile(r"\+?\(?\d(?:[\s().\-\u2013\u2014/\u2022]*\d){7,}")
_DATE = re.compile(
    r"(?:19|20)\d\d(?:\D+(?:19|20)\d\d)+|(?:19|20)\d\d\D\d\d\D\d\d|\d\d\D\d\d\D(?:19|20)\d\d"
)


@dataclass(frozen=True, slots=True)
class Page:
    """`text` keeps one line per text node, so words from different elements never join up."""

    url: str
    title: str
    text: str
    html: str


@dataclass(frozen=True, slots=True)
class _Word:
    raw: str
    folded: str
    gap: str  # what separates it from the word before


@dataclass(frozen=True, slots=True)
class _Named:
    start: int
    end: int
    clean: bool


def scrub(text: str) -> str:
    """Drop emails and phone numbers. Dates and year ranges stay."""

    def number(m: re.Match[str]) -> str:
        return m[0] if _DATE.fullmatch(m[0]) else ""

    return " ".join(_DIGITS.sub(number, _EMAIL.sub("", text)).split())


def _words(text: str) -> list[_Word]:
    text = unicodedata.normalize("NFC", text)
    out: list[_Word] = []
    end = 0
    for m in re.finditer(r"\w+", text):
        out.append(_Word(m[0], fold(m[0]), text[end : m.start()]))
        end = m.end()
    return out


def _marks(word: str) -> list[str]:
    """Letters and accents in any order: the tone in "Hoa" can sit on either vowel."""
    plain = word.casefold().replace("\u00f0", "\u0111")
    return sorted(unicodedata.normalize("NFD", plain))


def _spellings(name: str) -> list[list[_Word]]:
    """The name in both orders, and without initials. Dropping a full middle name is a guess."""
    words = [w for w in _words(name) if w.folded]
    out = [words, words[::-1]]
    if len(words) > 2 and all(len(w.folded) == 1 for w in words[1:-1]):
        out += [[words[0], words[-1]], [words[-1], words[0]]]
    return out


def _same_accents(spelling: list[_Word], found: list[_Word]) -> bool:
    def accented(words: list[_Word]) -> bool:
        return any(not w.raw.isascii() for w in words)

    if not (accented(spelling) and accented(found)):
        return True  # one side is typed without accents, so they cannot disagree
    return all(_marks(a.raw) == _marks(b.raw) for a, b in zip(spelling, found, strict=True))


def _joined(gap: str) -> bool:
    return gap.strip(" \t\u00a0") == ""


def _extends(word: _Word, gap: str, allowed: frozenset[str]) -> bool:
    return _joined(gap) and word.raw[0].isupper() and word.folded not in allowed


def _find_name(name: str, words: list[_Word]) -> list[_Named]:
    out: list[_Named] = []
    for spelling in _spellings(name):
        size = len(spelling)
        for i in range(len(words) - size + 1):
            run = words[i : i + size]
            if any(a.folded != b.folded for a, b in zip(spelling, run, strict=True)):
                continue
            if any(w.gap.strip(" .,'\t\n\u00a0") for w in run[1:]):
                continue
            before = i > 0 and _extends(words[i - 1], run[0].gap, _BEFORE)
            after = i + size < len(words) and _extends(words[i + size], words[i + size].gap, _ROLES)
            clean = _same_accents(spelling, run) and not before and not after
            out.append(_Named(i, i + size, clean))
    return out


def _another_name(words: list[_Word], start: int, end: int, own: set[str]) -> bool:
    """Two capitalised words in a row that are not theirs: another person, or a company."""
    for a, b in zip(words[start:end], words[start + 1 : end], strict=False):
        pair = (a, b)
        if (
            _joined(b.gap)
            and all(w.raw[0].isupper() for w in pair)
            and not any(w.folded in own or w.folded in _BEFORE for w in pair)
        ):
            return True
    return False


def names_person(name: str, page: Page | None, aliases: Sequence[str] = ()) -> Check:
    """checked: the page names them. open: cannot tell from here. absent: it names someone else."""
    tokens = set(fold(name).split())
    if page is None or len(tokens) < 2:
        return "open"
    title, text = _words(page.title), _words(page.text)
    found = [*_find_name(name, title), *_find_name(name, text)]
    if any(f.clean for f in found):
        return "checked"
    present = {t for w in (*title, *text) for t in w.folded.split()}
    everything = f" {fold(page.title)} {fold(page.text)} "
    nicknamed = any(fold(a) and f" {fold(a)} " in everything for a in aliases)
    # A nickname or the same words apart is a hint, never a confirmation.
    if found or nicknamed or tokens <= present or len(page.text) < MIN_PAGE_TEXT:
        return "open"
    return "absent"


def handle_matches(handle: str, name: str) -> bool:
    """A handle made only of this name's words, such as lanthi.vidu.106 for Vi Du Thi Lan."""
    flat = re.sub(r"[^a-z]", "", fold(unquote(handle)))
    tokens = fold(name).split()
    fillers = _FILLERS if len(tokens) > 2 else frozenset()

    def spells(rest: str, left: list[str], used: int) -> bool:
        if not rest:
            return used >= 2
        return any(
            rest.startswith(t)
            and spells(rest[len(t) :], left[:i] + left[i + 1 :], used + (t not in fillers))
            for i, t in enumerate(left)
        )

    return len(flat) >= MIN_HANDLE and spells(flat, tokens, 0)


def is_about(name: str, page: Page) -> bool:
    """The whole page is this person's: its title is their name, or its address is."""
    for segment in _SEGMENTS.split(page.title):
        words = [w for w in _words(segment) if w.folded]
        while words and words[-1].folded in _OWN_PAGE:
            words.pop()
        while words and words[0].folded in _BEFORE and len(words) > 2:
            words.pop(0)
        if any(f.clean and f.end - f.start == len(words) for f in _find_name(name, words)):
            return True
    try:
        labels = (urlsplit(page.url).hostname or "").split(".")[:-1]
    except ValueError:
        return False
    return any(handle_matches(label, name) for label in labels)


def same_person(
    name: str, page: Page | None, *, site: str | None, org: str, aliases: Sequence[str] = ()
) -> Check:
    """Like `names_person`, but checked needs a second tie: their site or their organization.

    Names repeat, so a page that only shares the name may be about anyone who has it.
    """
    named = names_person(name, page, aliases)
    if page is None or named != "checked":
        return named
    if site and re.search(rf"(?<![\w-]){re.escape(site)}(?![\w-])", f"{page.url} {page.html}"):
        return "checked"
    words = [w for w in _words(f"{page.title}\n{page.text}") if w.folded]
    wanted = fold(org).split()
    names = [f for f in _find_name(name, words) if f.clean]
    for i in range(len(words) - len(wanted) + 1 if wanted else 0):
        if [w.folded for w in words[i : i + len(wanted)]] == wanted and any(
            abs(i - f.start) <= NEAR_WORDS for f in names
        ):
            return "checked"
    return "open"


def check_evidence(name: str, quote: str, page: Page | None, aliases: Sequence[str] = ()) -> Check:
    """checked: the quote is there, about them. open: a person must look. absent: not about them.

    This proves the page says the words, not that the words prove the trait; the reader sees both.
    """
    named = names_person(name, page, aliases)
    wanted = [w.folded for w in _words(quote) if w.folded]
    if page is None or named != "checked":
        return named
    if len(wanted) < MIN_QUOTE_WORDS:
        return "open"
    words = [w for w in _words(page.text) if w.folded]
    size, own = len(wanted), set(fold(name).split())
    starts = [
        i
        for i in range(len(words) - size + 1)
        if words[i].folded == wanted[0] and [w.folded for w in words[i : i + size]] == wanted
    ]
    if starts and is_about(name, page):
        return "checked"
    names = [f for f in _find_name(name, words) if f.clean]
    linked = any(_linked(words, f, i, i + size, own) for i in starts for f in names)
    return "checked" if linked else "open"


def _linked(words: list[_Word], name: _Named, start: int, end: int, own: set[str]) -> bool:
    if name.end <= start:
        near = start - name.end <= NEAR_WORDS
        return near and not _another_name(words, name.end, start, own)
    if name.start >= end:
        # A role before a name ("our co-founder, Lan") counts only inside the same sentence.
        between = [w.gap for w in words[end : name.start + 1]]
        if any(re.search(r"[.!?\n]", gap) for gap in between):
            return False
        first = start
        while first > 0 and not re.search(r"[.!?\n]", words[first].gap):
            first -= 1
        return not _another_name(words, first, start, own) and not _another_name(
            words, end, name.start, own
        )
    return not _another_name(words, start, name.start, own)
