"""Whether a web page really says something about this person, and not about someone near them.

Every page is read as a list of people in order, and a quote belongs to the last person named before
it. The rules lean towards doubt: a wrong match is worse than asking the reader to look (D15). So
anything that might be another name counts as one, and a name inside a longer name ("Nguyen Lan" in
"Nguyen Lan Huong") is someone else.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Literal
from urllib.parse import unquote, urlsplit

from core.resolve import fold, names_match

Check = Literal["checked", "page", "open", "absent"]

NEAR_WORDS = 120
MIN_QUOTE_WORDS = 3
MIN_PAGE_TEXT = 200  # less than this is a script-only or blocked page
MIN_HANDLE = 5
LINES_ABOVE = 3  # the quote's own line and two above: name, role, fact
MAX_NAME_LINE = 5  # words; a longer line is a sentence, not a name
EXCERPT_LINES = 7  # on each side of a quote, for the second check
EXCERPT_WORDS = 150  # on each side, since some pages are one endless line

# Services that give each person their own address, so a page there can be theirs.
LINK_PAGES = ("linktr.ee", "beacons.ai", "bio.link", "about.me")
HOSTED_SITES = (
    "github.io", "substack.com", "medium.com", "wordpress.com", "blogspot.com", "notion.site",
    "sites.google.com", *LINK_PAGES,
)  # fmt: skip


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


# Capitalised words that are not part of a name, by why they appear next to one. All are folded.
_JOB = _set(
    "ceo cto coo cfo cpo cmo vp svp evp co founder founders cofounder founding dr mr mrs ms prof "
    "professor host speaker author writer editor engineer engineering developer designer director "
    "manager president chairman head lead senior junior staff principal software product data "
    "marketing sales design research chief executive officer technology technical operations "
    "financial finance growth machine learning ai ml full stack frontend backend web mobile "
    "project program business development human resources general partner board member vice "
    "associate assistant intern student analyst consultant architect scientist lecturer investor "
    "mc ts ths gs pgs advisor adviser indie hacker builder creator maker owner mentor coach phd mba"
)
_PAGE = _set(
    "linkedin twitter facebook instagram threads youtube tiktok github website email follow share "
    "bio about read more view profile contact home menu team speakers speaker people sponsor "
    "vietnam hanoi saigon singapore education experience background location projects research "
    "skills awards publications interests languages overview pinned writing work company careers"
)
_FUNCTION = _set(
    "by with meet about hi hello hey i im m am from the a an our my your his her their guest "
    "featuring feat ft interview when while after before as since if so but and or then now today "
    "because although like dear who is was in at on for to of this that these it she he they we "
    "you there here currently previously formerly also both"
)
_HONORIFIC = _set("ong ba anh chi co chu bac em")  # forms of address, but also given names
# As written, because "chu" also stands for "owner of" and "co" for "has".
_ADDRESS = frozenset(
    (
        "\u00f4ng",
        "b\u00e0",
        "anh",
        "ch\u1ecb",
        "c\u00f4",
        "ch\u00fa",
        "b\u00e1c",
        "em",
        "b\u1ea1n",
        "th\u1ea7y",
    )
)
# Before a form of address these make it a group: "cac ban" (all of you), "tre em" (children).
_GROUP = _set("cac nhung tre anh chi")
_FAMILY = _set(
    "nguyen tran le pham hoang huynh phan vu vo dang bui do ho ngo duong ly dinh dao doan truong "
    "trinh mai cao ta luong luu to ha lam thai chau quach vuong phung kieu"
)
_PARTICLES = _set("van von de da di der den la bin al el dos ten")
_PLACE_BEFORE = _set("in at of from near o tai cua")  # "of Example Tools" is not a person
_VERBS = _set("is was has joined founded leads led runs works worked la lam tung hien")
_OWN_PAGE = _set(
    "s blog weblog website site homepage home page portfolio profile cv resume official"
)
_ALSO_NAMES = _set("an my to")  # English words above, but Vietnamese names too
# Places and titles that Vietnamese pages capitalise like names.
_PHRASES = re.compile(
    r"\b(?:ha noi|viet nam|ho chi minh|da nang|giam doc|dieu hanh|dong sang lap|sang lap|"
    r"truong phong)\b"
)
_FILLERS = _set("thi van")  # middle names shared by millions
# Names found on almost every page, and words that name no organization at all.
_COMMON_ORGS = _set(
    "facebook google youtube zalo tiktok linkedin instagram twitter x meta apple spotify microsoft "
    "freelance freelancer independent stealth base"
)
_BESIDE = (_JOB | _FUNCTION) - _ALSO_NAMES

_SEGMENTS = re.compile(r"\s*[|\u00b7\u2022\u2014\u2013:()\[\]]\s*|\s+-\s+")
_FRONT = re.compile(
    r"/?(?:[a-z]{2}(?:-[a-z]{2})?|home|index\.html?|about(?:-me)?|~[\w.-]+|@[\w.-]+|view/[\w-]+)?/?",
    re.IGNORECASE,
)
_STOP = re.compile(r"[.!?\n]")

_AT, _DOT = r"(?:@|\s?[\[(]at[\])]\s?)", r"(?:\.|\s?[\[(]dot[\])]\s?)"
_EMAIL = re.compile(rf"(?<![\w.+-])[\w.+-]+{_AT}[\w-]+(?:{_DOT}[\w-]+)+", re.IGNORECASE)
_SPACED_EMAIL = re.compile(
    r"(?<![\w.+-])([\w.+-]+)\s?@\s+((?:[\w-]+\.)+[a-z]{2,})\b", re.IGNORECASE
)
_MAILBOX = re.compile(r"(?:gmail|yahoo|hotmail|outlook|icloud)\.", re.IGNORECASE)
_DIGITS = re.compile(r"\+?\(?\d(?:[\s().,\-\u2013\u2014/\u2022\u00b7]*\d){7,}")
_YEAR = r"(?:19|20)\d\d"
_DATE = re.compile(
    rf"(?:\d\d?[/.-])?{_YEAR}(?:\D+(?:\d\d?[/.-])?{_YEAR})+(?!\d)|{_YEAR}\D\d\d\D\d\d(?!\d)|\d\d\D\d\d\D{_YEAR}(?!\d)"
)
_AMOUNT = re.compile(r"(?!84\D)[1-9]\d{0,2}(?:([.,])\d{3})(?:\1\d{3})*")

_CALL = re.compile(
    r"(?:zalo|phone|tel|call|hotline|whatsapp|\bs?[d\u0111]t|li\u00ean h\u1ec7"
    r"|\u0111i\u1ec7n tho\u1ea1i)\W*$",
    re.IGNORECASE,
)
# These words also come before user counts, so only the shape of a Vietnamese mobile is a phone.
_MOBILE = re.compile(r"(?:mobile|cell)\W*[35789]\d\d\.\d{3}\.\d{3}$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Page:
    """`text` keeps one line per text node, so words from different elements never join up."""

    url: str
    title: str
    text: str
    html: str
    heading: str = ""


@dataclass(frozen=True, slots=True)
class _Word:
    raw: str
    folded: str
    gap: str  # what separates it from the word before

    @property
    def capital(self) -> bool:
        return self.raw[0].isupper()


@dataclass(frozen=True, slots=True)
class _Named:
    start: int
    end: int
    clean: bool
    polite: bool = False  # clean only if the word before is a form of address


def scrub(text: str) -> str:
    """Drop emails and phone numbers. Dates, year ranges, and amounts stay."""

    def number(m: re.Match[str]) -> str:
        if _AMOUNT.fullmatch(m[0]):
            before = m.string[: m.start()][-20:]
            return "" if _CALL.search(before) or _MOBILE.search(before + m[0]) else m[0]
        if date := _DATE.match(m[0]):
            rest = m[0][date.end() :]
            return m[0] if sum(c.isdigit() for c in rest) < 8 else date[0]
        return ""

    def spaced(m: re.Match[str]) -> str:
        # "Founder @ example.com" and "PM @ Example.com" are jobs, not addresses.
        job = set(fold(m[1]).split()) <= _JOB
        company = m[2][0].isupper() and not _MAILBOX.match(m[2])
        return m[0] if job or company else ""

    text = _SPACED_EMAIL.sub(spaced, _EMAIL.sub("", text))
    return " ".join(_DIGITS.sub(number, text).split())


@lru_cache(maxsize=50_000)
def _folded(word: str) -> str:
    return fold(word)


def _words(text: str) -> list[_Word]:
    text = unicodedata.normalize("NFC", text)
    out: list[_Word] = []
    end = 0
    for m in re.finditer(r"\w+", text):
        if folded := _folded(m[0]):
            out.append(_Word(m[0], folded, text[end : m.start()]))
            end = m.end()
    return out


def _marks(word: str) -> list[str]:
    """Letters and accents in any order: the tone in "Hoa" can sit on either vowel."""
    plain = word.casefold().replace("\u00f0", "\u0111")
    return sorted(unicodedata.normalize("NFD", plain))


def _accented(words: Sequence[_Word]) -> bool:
    return any(not w.raw.isascii() for w in words)


def _same_accents(a: Sequence[_Word], b: Sequence[_Word]) -> bool:
    if not (_accented(a) and _accented(b)):
        return True  # one side is typed without accents, so they cannot disagree
    return all(_marks(x.raw) == _marks(y.raw) for x, y in zip(a, b, strict=True))


def _spellings(name: str) -> list[list[_Word]]:
    """The name with the family name last or first, and without initials."""
    words = _words(name)
    out = [words, words[-1:] + words[:-1], words[1:] + words[:1]]
    if len(words) > 2 and all(len(w.folded) == 1 for w in words[1:-1]):
        out += [[words[0], words[-1]], [words[-1], words[0]]]
    return [s for i, s in enumerate(out) if s not in out[:i]]


def _joined(gap: str) -> bool:
    return not gap.strip(" \t\u00a0") or gap in ("-", "\u2010", "\u2011", "'", "\u2019")


def _within_name(gap: str) -> bool:
    return _joined(gap) or not gap.strip(" .,\t\n\u00a0")


def _find_name(name: str, words: list[_Word]) -> list[_Named]:
    """Where the name is written. Clean means nothing beside it makes it a longer name."""
    out: dict[int, _Named] = {}
    places: dict[str, list[int]] = {}
    firsts = {s[0].folded for s in _spellings(name) if s}
    for i, w in enumerate(words):
        if w.folded in firsts:
            places.setdefault(w.folded, []).append(i)
    for spelling in filter(None, _spellings(name)):
        size = len(spelling)
        for i in places.get(spelling[0].folded, ()):
            run = words[i : i + size]
            if [w.folded for w in run] != [w.folded for w in spelling]:
                continue
            if not all(_within_name(w.gap) for w in run[1:]):
                continue
            before, after = words[i - 1] if i else None, words[i + size : i + size + 1]
            polite = longer = False
            if before is not None and _joined(run[0].gap) and before.capital:
                # "Chi Nguyen Lan" addresses Nguyen Lan, but "Anh Minh Nguyen" may be one name.
                address = before.folded in _HONORIFIC
                polite = address and run[0].folded not in _FAMILY
                longer = not (address or before.folded in _BESIDE)
            longer = longer or any(
                _joined(w.gap) and w.capital and w.folded not in _BESIDE for w in after
            )
            fits = _same_accents(spelling, run) and not longer
            if i not in out or (fits and not out[i].clean):
                out[i] = _Named(i, i + size, fits and not polite, fits and polite)
    # Named without it elsewhere on the page, "Anh Minh Nguyen" is Minh Nguyen addressed politely.
    certain = any(f.clean for f in out.values())
    return [replace(out[i], clean=out[i].clean or (certain and out[i].polite)) for i in sorted(out)]


def _runs(words: list[_Word]) -> Iterator[tuple[int, int]]:
    """Capitalised words in a row, allowing "J. Sample" and "Jan van Berg"."""
    i, n = 0, len(words)
    while i < n:
        if not words[i].capital:
            i += 1
            continue
        end = i + 1
        while end < n:
            w = words[end]
            initial = len(words[end - 1].raw) == 1 and w.gap == ". "
            if w.capital and (_joined(w.gap) or initial):
                end += 1
            elif (
                w.raw in _PARTICLES
                and end + 1 < n
                and words[end + 1].capital
                and _joined(w.gap)
                and _joined(words[end + 1].gap)
            ):
                end += 2
            else:
                break
        yield i, end
        i = end


def _name_words(words: Sequence[_Word]) -> list[_Word]:
    """What is left of a run of capitals once titles and page words are taken away."""
    rest = [w for w in words if w.folded not in _JOB | _PAGE]
    start, titles = 0, _FUNCTION - _ALSO_NAMES
    while start < len(rest) and (
        rest[start].folded in titles
        or (
            len(rest) - start > 1
            and rest[start].folded in _HONORIFIC
            and rest[start + 1].folded in _FAMILY
        )
    ):
        start += 1
    return rest[start:]


def _others(
    words: list[_Word], own: frozenset[str], called: frozenset[str] = frozenset()
) -> list[int]:
    """Where someone who is not this person may be named. Companies can be caught too.

    `called`: their one-word nicknames, which count only after a form of address ("anh Tony").
    """
    found: set[int] = set()
    if not words:
        return []

    def is_other(part: Sequence[_Word], at_least: int) -> bool:
        rest = _name_words(part)
        left = _PHRASES.sub("", " ".join(w.folded for w in rest)).split()
        rest = [w for w in rest if w.folded in left]
        if len(rest) > 1 and rest[0].folded in _HONORIFIC and {w.folded for w in rest[1:]} <= own:
            rest = rest[1:]  # "Chi Lan" is Nguyen Lan herself
        return len(rest) >= at_least and not {w.folded for w in rest} <= own

    for start, end in _runs(words):
        before = words[start - 1].folded if start else ""
        after_place = before in _PLACE_BEFORE and _joined(words[start].gap)
        after_job = before in _JOB and words[start].gap == ", "  # "Founder, Example Tools"
        if not (after_place or after_job) and is_other(words[start:end], 2):
            found.add(start)
    lines = [i for i, w in enumerate(words) if i == 0 or "\n" in w.gap]
    for start, end in zip(lines, [*lines[1:], len(words)], strict=True):
        line = words[start:end]
        short = len(line) <= MAX_NAME_LINE and all(
            _joined(w.gap) or w.gap == ". " for w in line[1:]
        )
        if short and all(w.capital or w.raw in _PARTICLES for w in line) and is_other(line, 1):
            found.add(start)
    for i in range(len(words) - 1):
        # "Minh is ..." at the start of a sentence. "M\u00ecnh" is "I", not the name Minh.
        opens = i == 0 or _STOP.search(words[i].gap)
        subject = opens and words[i].capital and words[i + 1].folded in _VERBS
        if subject and words[i].raw.casefold() != "m\u00ecnh" and is_other(words[i : i + 1], 1):
            found.add(i)
        # "anh Tuan" in the middle of a sentence is someone, also with one name only.
        given = words[i + 1]
        group = i > 0 and _joined(words[i].gap) and words[i - 1].folded in _GROUP
        address = unicodedata.normalize("NFC", words[i].raw) in _ADDRESS and not group
        named = given.capital and _joined(given.gap)
        if address and named and given.folded not in own | called | _JOB | _PAGE:
            found.add(i)
    return sorted(found)


_UNITS = _set(
    "lab laboratory university college institute school department center centre group hall"
)


def names_someone_with(part: str, name: str, text: str) -> bool:
    """Someone else in the text shares this part of the name, as Wei Wang does with Minh Wang."""
    words, own = _words(text), frozenset(fold(name).split())
    others = set(_others(words, own))
    runs = ({w.folded for w in words[i:end]} for i, end in _runs(words) if i in others)
    return any(part in run and _UNITS.isdisjoint(run) for run in runs)


def names_person(name: str, page: Page | None, aliases: Sequence[str] = ()) -> Check:
    """checked: the page names them. open: cannot tell from here. absent: it names someone else."""
    tokens = fold(name).split()
    if page is None or len(tokens) < 2:
        return "open"
    title, text = _words(page.title), _words(page.text)
    found = [*_find_name(name, title), *_find_name(name, text)]
    if any(f.clean for f in found):
        return "checked"
    present = {t for w in (*title, *text) for t in w.folded.split()}
    everything = f" {fold(page.title)} {fold(page.text)} "
    nicknamed = any(fold(a) and f" {fold(a)} " in everything for a in aliases)
    # A nickname, a missing middle name, or the words apart is a hint, never a confirmation.
    if found or nicknamed or {tokens[0], tokens[-1]} <= present or len(page.text) < MIN_PAGE_TEXT:
        return "open"
    return "absent"


def names_agree(name: str, written: str) -> bool:
    """Whether a profile's own name field is this name, in any order and with or without accents."""
    words = _words(re.sub(r"\([^)]*\)", " ", written))
    if any(f.clean and f.end - f.start == len(words) for f in _find_name(name, words)):
        return True
    if not names_match(name, " ".join(w.raw for w in words)):
        return False
    short, long = sorted((_words(name), words), key=len)
    known = [_marks(w.raw) for w in long]
    return not (_accented(short) and _accented(long)) or all(_marks(w.raw) in known for w in short)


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


def _is_name(name: str, title: str) -> bool:
    """A title or heading that is this name, perhaps with a greeting or a job beside it."""
    own = frozenset(fold(name).split())
    for segment in _SEGMENTS.split(title):
        pieces = [_words(piece) for piece in segment.split(",")]
        for words in pieces:
            while words and words[-1].folded in _OWN_PAGE:
                words = words[:-1]
            while len(words) > 2 and words[0].folded in _FUNCTION | _JOB:
                words = words[1:]
            whole = any(f.clean and f.end - f.start == len(words) for f in _find_name(name, words))
            if whole and not any(_others(p, own) for p in pieces):
                return True
    return False


def _address(url: str) -> tuple[str, str]:
    try:
        parts = urlsplit(url)
        return (parts.hostname or "").lower().rstrip(".").removeprefix("www."), parts.path
    except ValueError:
        return "", ""


def _is_hosted(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in HOSTED_SITES)


def address_is_theirs(name: str, url: str) -> bool:
    host, path = _address(url)
    parts = host.split(".")[:-1]
    if _is_hosted(host):
        parts += [path.strip("/").split("/")[0]]
    return any(handle_matches(part, name) for part in parts)


def is_about(name: str, page: Page) -> bool:
    """The page is about this person: its title is their name, or its address is."""
    return _is_name(name, page.title) or address_is_theirs(name, page.url)


def is_own_site(name: str, page: Page) -> bool:
    """The person runs this page. A profile on someone else's site is about them but not theirs."""
    host, path = _address(page.url)
    front = _FRONT.fullmatch(path) is not None or host in LINK_PAGES
    named = _is_name(name, page.title) or _is_name(name, page.heading)
    return address_is_theirs(name, page.url) or (front and named)


def _site_key(name: str, site: str) -> str:
    """What an address on this person's site starts with. Shared hosts need the path too."""
    host, path = _address(site)
    theirs = any(handle_matches(part, name) for part in host.split(".")[:-1])
    return host if theirs else host + path.rstrip("/")


def _same_line(words: list[_Word], name: str, org: str) -> bool:
    wanted = fold(org).split()
    if not wanted or set(wanted) <= _COMMON_ORGS:
        return False
    names = [f for f in _find_name(name, words) if f.clean]
    line, lines = 0, []
    for w in words:
        line += "\n" in w.gap
        lines.append(line)
    with_name = {lines[f.start] for f in names}
    for i in range(len(words) - len(wanted) + 1):
        if words[i].folded != wanted[0] or lines[i] not in with_name:
            continue
        end = i + len(wanted)
        after = words[end] if end < len(words) else None
        longer = after and _joined(after.gap) and after.capital and after.folded not in _JOB
        if [w.folded for w in words[i:end]] == wanted and words[i].capital and not longer:
            return True
    return False


def same_person(
    name: str, page: Page | None, *, site: str, org: str, aliases: Sequence[str] = ()
) -> Check:
    """Like `names_person`, but checked needs a second tie: their site or their organization.

    Names repeat, so a page that only shares the name may be about anyone who has it.
    """
    key = _site_key(name, site) if site else ""
    if page and key:
        host, path = _address(page.url)
        if re.match(rf"(?:[\w-]+\.)*{re.escape(key)}(?![\w.-])", host + path):
            # Their posts rarely repeat their name, but a site can turn out to be a company's.
            sure = address_is_theirs(name, site) or names_person(name, page) == "checked"
            return "checked" if sure else "open"
    named = names_person(name, page, aliases)
    if page is None or named != "checked":
        return named
    if key and re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", page.html):
        return "checked"
    return "checked" if _same_line(_words(f"{page.title}\n{page.text}"), name, org) else "open"


def check_evidence(name: str, quote: str, page: Page | None, aliases: Sequence[str] = ()) -> Check:
    """checked: the quote is there, about them. page: both are there, maybe about someone else.
    open: it could not be confirmed here. absent: the page is not about them.

    This proves the page says the words, not that the words prove the trait. `excerpt` is what the
    second check reads to decide that.
    """
    named = names_person(name, page, aliases)
    if page is None or named != "checked":
        return named
    size = len(_words(quote))
    if size < MIN_QUOTE_WORDS:
        return "open"
    words = _words(page.text)
    starts = _starts(quote, words)
    if not starts:
        return "open"
    return "page" if _said_of(name, page, words, starts, size, aliases) is None else "checked"


def excerpt(name: str, quote: str, page: Page, aliases: Sequence[str] = ()) -> str:
    """The page's title and the lines around the quote, from the last mention of the name on."""
    words, size = _words(page.text), len(_words(quote))
    starts = _starts(quote, words)
    if not starts:
        return ""
    said = _said_of(name, page, words, starts, size, aliases)
    at = starts[0] if said is None else said
    lines = [i for i, w in enumerate(words) if i == 0 or "\n" in w.gap]
    first, last = bisect_right(lines, at) - 1, bisect_right(lines, at + size - 1)
    start = lines[max(0, first - EXCERPT_LINES)]
    end = (*lines, len(words))[min(len(lines), last + EXCERPT_LINES)]
    named = [f.start for f in _find_name(name, words) if f.clean and f.start < at]
    if named and at - named[-1] <= NEAR_WORDS:
        start = min(start, named[-1])
    start, end = max(start, at - EXCERPT_WORDS), min(end, at + size + EXCERPT_WORDS)
    text = "".join((w.gap if i else "") + w.raw for i, w in enumerate(words[start:end]))
    closing = words[end].gap if end < len(words) else ""
    return "\n".join(filter(None, map(scrub, [page.title, *(text + closing).split("\n")])))


def _starts(quote: str, words: list[_Word]) -> list[int]:
    wanted = [w.folded for w in _words(quote)]
    if not wanted:
        return []
    return [
        i
        for i, w in enumerate(words)
        if w.folded == wanted[0] and [x.folded for x in words[i : i + len(wanted)]] == wanted
    ]


def _said_of(
    name: str, page: Page, words: list[_Word], starts: list[int], size: int, aliases: Sequence[str]
) -> int | None:
    """The first of these places where the quote is said about this person."""
    mine = [f for f in _find_name(name, words) if f.clean]
    # "Anh Lan Example" starts one word before the name that was found in it.
    addressed = {f.start - 1 for f in mine if f.polite}
    own, called = frozenset(fold(name).split()), frozenset(map(fold, aliases))
    others = [i for i in _others(words, own, called) if i not in addressed]
    about = is_about(name, page)
    return next((i for i in starts if _belongs(words, mine, others, i, i + size, about)), None)


def _belongs(
    words: list[_Word], mine: list[_Named], others: list[int], start: int, end: int, about: bool
) -> bool:
    """Whether the words from start to end are said about this person rather than someone else."""

    def other_in(a: int, b: int) -> bool:
        return bisect_left(others, b) > bisect_left(others, a)

    def back_to(stop: re.Pattern[str] | str, times: int = 1) -> int:
        i = start
        while i > max(0, start - 2 * NEAR_WORDS):
            times -= bool(re.search(stop, words[i].gap))
            if times == 0:
                break
            i -= 1
        return i

    if other_in(start, start + 1) and any(w.folded in _VERBS for w in words[start + 1 : start + 4]):
        return False  # "Minh Sample is ...": the quote is openly about someone else
    after = bisect_left(mine, start, key=lambda f: f.start)
    following = mine[after] if after < len(mine) else None
    if following and following.end <= end:
        return not other_in(start, following.start)
    if following and following.start >= end:
        # A role before a name ("our co-founder, Lan") counts only inside the same sentence.
        gaps = (w.gap for w in words[end : min(following.start + 1, end + NEAR_WORDS)])
        if following.start - end < NEAR_WORDS and not any(_STOP.search(g) for g in gaps):
            return not other_in(back_to(_STOP), following.start)
    before = mine[after - 1] if after else None
    if before and before.end <= start:
        near = about or start - before.end <= NEAR_WORDS
        if near and not other_in(before.end, start):
            return True
    # On a page about them, only a name just above the quote takes it away.
    return about and not other_in(back_to("\n", LINES_ABOVE), start)
