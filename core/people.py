"""Multi-criteria people search: who matches school, degree, employer, place, and background.

The caller (an agent, or the CLI) turns a sentence into `Criteria`; this module never calls an LLM.
It searches for every criterion together, then relaxes one or more at a time, because public
records are incomplete. Each person is then judged criterion by criterion, and every verdict other
than "unknown" links to the page that supports it.

Background (for example "Vietnamese") is matched only on what people publish about themselves:
their biography, or schooling in that country. A name is never evidence.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from itertools import combinations
from typing import Any, Literal

from core.http import SourceError
from core.models import Entity, Hit, SourceName, SourceQuery, utcnow
from core.resolve import fold, org_named, orgs_overlap, resolve_identity
from core.sources import SOURCES
from core.sources.base import BaseSource
from core.sources.openalex import OpenAlex
from core.sources.orcid import Orcid, solr_phrase

Status = Literal["met", "partial", "mismatch", "unknown"]
Level = Literal["phd", "masters", "bachelors"]

STATUS_POINTS: dict[Status, float] = {"met": 1.0, "partial": 0.4, "unknown": 0.0, "mismatch": -0.3}
MAX_REGISTRY_QUERIES = 16
MAX_RECORDS = 200
ROWS_PER_QUERY = 200
MAX_OPENALEX_EMPLOYERS = 4
MAX_EXA_QUERIES = 4
RECORD_WORKERS = 8
MAX_FAILED_RECORDS = 10  # a registry failing this often is down or limiting us: stop asking
RECENT_YEARS = 2  # a paper affiliation this fresh is treated as current
LONGEST_DEGREE_YEARS = 7  # an open-ended degree older than this is assumed finished

_LEVELS: dict[Level, re.Pattern[str]] = {
    "phd": re.compile(r"\b(ph ?d|d ?phil|doctorate|doctoral|doctor of philosophy)\b"),
    "masters": re.compile(r"\b(masters?|m ?s|m ?sc|m ?a|m ?eng|m ?b ?a|m ?phil)\b"),
    "bachelors": re.compile(r"\b(bachelors?|b ?s|b ?sc|b ?a|b ?eng|undergraduate)\b"),
}
_NOT_A_DEGREE = re.compile(r"\b(post|pre) ?doc")
_STUDENT = re.compile(r"\b(student|candidate)\b")

US_STATES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca",
    "colorado": "co", "connecticut": "ct", "delaware": "de", "florida": "fl", "georgia": "ga",
    "hawaii": "hi", "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia",
    "kansas": "ks", "kentucky": "ky", "louisiana": "la", "maine": "me", "maryland": "md",
    "massachusetts": "ma", "michigan": "mi", "minnesota": "mn", "mississippi": "ms",
    "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv", "new hampshire": "nh",
    "new jersey": "nj", "new mexico": "nm", "new york": "ny", "north carolina": "nc",
    "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or", "pennsylvania": "pa",
    "rhode island": "ri", "south carolina": "sc", "south dakota": "sd", "tennessee": "tn",
    "texas": "tx", "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa",
    "west virginia": "wv", "wisconsin": "wi", "wyoming": "wy",
}  # fmt: skip
STATE_NAMES = {code: name for name, code in US_STATES.items()}
CITY_AND_STATE = frozenset({"new york", "washington"})
NYC_BOROUGHS = frozenset({"brooklyn", "bronx", "manhattan", "queens", "staten island"})
PLACE_ALIASES = {
    "usa": "united states", "united states of america": "united states", "uk": "united kingdom",
    "viet nam": "vietnam", "ha noi": "hanoi", "danang": "da nang", "nyc": "new york",
    "new york city": "new york", "ho chi minh city": "ho chi minh", "saigon": "ho chi minh",
    "hcmc": "ho chi minh", "tp ho chi minh": "ho chi minh",
}  # fmt: skip
COUNTRIES = {
    "us": "united states", "vn": "vietnam", "cn": "china", "in": "india", "kr": "south korea",
    "jp": "japan", "tw": "taiwan", "th": "thailand", "ph": "philippines", "id": "indonesia",
    "my": "malaysia", "sg": "singapore", "ca": "canada", "gb": "united kingdom", "au": "australia",
    "de": "germany", "fr": "france", "mx": "mexico", "br": "brazil", "ng": "nigeria",
}  # fmt: skip

# Cities that free-text profiles often list without the country.
CITY_COUNTRIES = dict.fromkeys(
    ("hanoi", "ho chi minh", "da nang", "hai phong", "can tho", "nha trang"), "vietnam"
)


def _clean(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(" ".join(v.split()) for v in values if fold(v)))


@dataclass(frozen=True, slots=True)
class Criteria:
    """Each list holds alternatives: any one of them satisfies the criterion."""

    schools: tuple[str, ...] = ()
    degree: Level | None = None
    fields: tuple[str, ...] = ()
    employers: tuple[str, ...] = ()
    locations: tuple[str, ...] = ()
    backgrounds: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("schools", "fields", "employers", "locations", "backgrounds", "keywords"):
            object.__setattr__(self, name, _clean(getattr(self, name)))
        if self.degree is not None and self.degree not in _LEVELS:
            raise ValueError(f"degree must be one of {', '.join(_LEVELS)}")
        if not self.names():
            raise ValueError("give at least one criterion")

    def names(self) -> list[str]:
        """The criteria in use. Degree and field are one: a PhD in X, not a PhD plus X."""
        present = {
            "school": self.schools,
            "degree": self.degree or self.fields,
            "employer": self.employers,
            "location": self.locations,
            "background": self.backgrounds,
            "keyword": self.keywords,
        }
        return [name for name, value in present.items() if value]


@dataclass(frozen=True, slots=True)
class Match:
    criterion: str
    status: Status
    evidence: str = ""
    source_url: str | None = None

    def __post_init__(self) -> None:
        if self.status != "unknown" and not (self.source_url or "").startswith("http"):
            raise ValueError(f"{self.criterion}: a {self.status} verdict needs a source_url")


@dataclass(frozen=True, slots=True)
class Person:
    entity: Entity
    matches: list[Match]

    @property
    def met(self) -> int:
        return sum(m.status == "met" for m in self.matches)

    @property
    def score(self) -> float:
        return round(sum(STATUS_POINTS[m.status] for m in self.matches), 2)


@dataclass(frozen=True, slots=True)
class SearchStep:
    """One query, so the caller can see what was and was not covered."""

    source: SourceName
    query: str
    found: int | None
    read: int
    note: str = ""


@dataclass(frozen=True, slots=True)
class PeopleResult:
    criteria: Criteria
    people: list[Person]
    steps: list[SearchStep]
    not_shown: int = 0  # candidates cut by `limit`
    generated_at: str = field(default_factory=lambda: utcnow().isoformat())


# --- facts: one shape for every source --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Fact:
    kind: Literal["education", "employment", "affiliation", "place", "bio", "topic"]
    url: str
    org: str = ""
    text: str = ""  # degree or title plus department; free text for bio and topic
    city: str = ""
    region: str = ""
    country: str = ""
    start: int | None = None
    end: int | None = None
    outdated: bool = False  # no end date, but a newer open-ended entry is in another city

    @property
    def current(self) -> bool:
        if self.outdated:
            return False
        year = utcnow().year
        if self.kind == "affiliation":
            return self.end is not None and self.end >= year - RECENT_YEARS
        if self.kind == "employment":
            return self.start is not None if self.end is None else self.end > year
        return self.kind == "place"

    def __str__(self) -> str:
        if self.kind in ("bio", "topic"):
            return self.text
        place = ", ".join(p for p in (self.city, self.region) if p)
        years = ""
        if self.start or self.end:
            years = f"{self.start or '?'} to {self.end or 'now or unstated'}"
        listed = "Papers list " if self.kind == "affiliation" else ""
        return listed + ", ".join(p for p in (self.text, self.org, place, years) if p)


def _past(f: _Fact) -> str:
    """Why a fact that is not current is not."""
    if f.outdated:
        return "May be out of date, a newer entry is elsewhere"
    if f.kind == "education" and _unfinished(f):
        return "Listed as a student"
    if f.start is None and f.end is None:
        return "Dates not given, may be past"
    return "Ended or ends this year" if f.end == utcnow().year else "In the past"


def _flag_outdated(facts: list[_Fact]) -> list[_Fact]:
    """People often leave old jobs without an end date; the newest open entry wins."""
    ongoing = [f for f in facts if f.kind in ("education", "employment") and f.end is None]

    def outdated(f: _Fact) -> bool:
        if f.kind == "affiliation":
            return any(
                n.kind == "affiliation" and n.url == f.url and (n.end or 0) > (f.end or 0)
                for n in facts
            )
        return (
            f in ongoing
            and f.kind == "employment"
            and f.start is not None
            and any(
                (n.start or 0) > (f.start or 0)
                and n.city
                and f.city
                and _place(n.city) != _place(f.city)
                for n in ongoing
            )
        )

    return [replace(f, outdated=True) if outdated(f) else f for f in facts]


def _place(name: str) -> str:
    folded = fold(name)
    return PLACE_ALIASES.get(folded, folded)


def _split_place(place: str | None) -> tuple[str, str]:
    city, _, region = (place or "").partition(",")
    return city.strip(), region.strip()


def _year(value: Any) -> int | None:
    m = re.search(r"\b(19|20)\d{2}\b", str(value or ""))
    return int(m.group(0)) if m else None


def _facts(h: Hit) -> list[_Fact]:
    p = h.payload
    out: list[_Fact] = []
    kinds: tuple[Literal["education", "employment"], ...] = ("education", "employment")
    for kind in kinds:  # ORCID
        for e in p.get(kind) or []:
            text = ", ".join(x for x in (e.get("title"), e.get("department")) if x)
            out.append(
                _Fact(
                    kind, h.url, e["org"], text, e.get("city") or "", e.get("region") or "",
                    (e.get("country") or "").lower(), e.get("start"), e.get("end"),
                )
            )  # fmt: skip
    for w in p.get("work_history") or []:  # Exa
        dates = w.get("dates") or {}
        org = (w.get("company") or {}).get("name") or ""
        city, region = _split_place(w.get("location"))
        out.append(
            _Fact(
                "employment", h.url, org, w.get("title") or "", city, region, "",
                _year(dates.get("from")), _year(dates.get("to")),
            )
        )  # fmt: skip
    for s in p.get("education_history") or []:  # Exa
        dates = s.get("dates") or {}
        org = (s.get("institution") or {}).get("name") or ""
        years = _year(dates.get("from")), _year(dates.get("to"))
        out.append(_Fact("education", h.url, org, s.get("degree") or "", "", "", "", *years))
    for a in p.get("affiliations") or []:  # OpenAlex
        out.append(_Fact("affiliation", h.url, a["org"], "", "", "", "", a["start"], a["end"]))
    if p.get("location"):
        city, region = _split_place(str(p["location"]))
        out.append(_Fact("place", h.url, city=city, region=region))
    if p.get("bio"):
        out.append(_Fact("bio", h.url, text=str(p["bio"])))
    topics = [*(p.get("keywords") or []), *(p.get("topics") or [])]
    topics += (p.get("research") or {}).get("areas") or []
    if topics:
        out.append(_Fact("topic", h.url, text="; ".join(str(t) for t in topics)))
    return out


# --- judging one person -----------------------------------------------------------------------


# Cutting these would also match physical, police, and medicinal.
_WHOLE_WORDS = frozenset({"physics", "policy", "medicine"})


def _stem(token: str) -> str:
    if token in _WHOLE_WORDS:
        return token
    return token[:-1] if len(token) > 5 else token  # psychology ~ psychological


def _same_word(word: str, token: str) -> bool:
    if len(token) <= 3:
        return word in (token, f"{token}s")  # "art" is not "artificial"
    return word.startswith(_stem(token))


def _phrase_at(words: list[str], tokens: list[str]) -> bool:
    at = 0
    for n, token in enumerate(tokens):
        if n and token != "and" and words[at : at + 1] == ["and"]:
            at += 2  # "electrical engineering" ~ "electrical and computer engineering"
        if at >= len(words) or not _same_word(words[at], token):
            return False
        at += 1
    return True


def _mentions(text: str, terms: Iterable[str]) -> bool:
    """The words of a term must stand together: an MS in Computer Engineering is not CS."""
    words = fold(text.replace("&", " and ")).split()
    phrases = [fold(t.replace("&", " and ")).split() for t in terms]
    return any(_phrase_at(words[i:], p) for p in phrases for i in range(len(words)))


def _names(text: str, terms: Iterable[str]) -> bool:
    """Whole words only: "Indiana" does not name "India"."""
    return any(f" {fold(t)} " in f" {fold(text)} " for t in terms)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[.;!?\n]+", text) if s.strip()]


def _quote(f: _Fact, says: Callable[[str], bool]) -> str:
    """The fact itself, or from a long text only the sentence that supports the verdict."""
    if f.kind != "bio":
        return str(f)
    return next((s for s in _sentences(f.text) if says(s)), f.text)


def _has_level(text: str, level: Level) -> bool:
    folded = fold(text)
    return bool(_LEVELS[level].search(folded)) and not _NOT_A_DEGREE.search(folded)


def _unfinished(f: _Fact) -> bool:
    if _STUDENT.search(fold(f.text)):
        return f.end is None or f.end >= utcnow().year
    recent = f.start is not None and f.start >= utcnow().year - LONGEST_DEGREE_YEARS
    return (f.end is None and recent) or (f.end is not None and f.end > utcnow().year)


_SHORTER = "Only a shorter name is listed, may be a different place"


def _school(facts: list[_Fact], c: Criteria) -> Match:
    at = [f for f in facts if any(org_named(f.org, s) for s in c.schools)]
    for f in at:
        if f.kind == "education":
            return Match("school", "met", str(f), f.url)
    for f in at:
        return Match(
            "school", "partial", f"Worked or published there, no studies listed: {f}", f.url
        )
    broader = next((f for f in facts if f.org and orgs_overlap([f.org], c.schools)), None)
    if broader:
        return Match("school", "partial", f"{_SHORTER}: {broader}", broader.url)
    return Match("school", "unknown")


def _degree(facts: list[_Fact], c: Criteria) -> Match:
    education = [f for f in facts if f.kind == "education"]
    leveled = [f for f in education if c.degree is None or _has_level(f.text, c.degree)]
    exact = [f for f in leveled if not c.fields or _mentions(f.text, c.fields)]
    for f in sorted(exact, key=_unfinished):
        if _unfinished(f):
            return Match("degree", "partial", f"May still be in progress: {f}", f.url)
        return Match("degree", "met", str(f), f.url)
    related = next((f for f in facts if f.text and _mentions(f.text, c.fields)), None)
    if related:
        seen = _quote(related, lambda s: _mentions(s, c.fields))[:160]
    if related and c.degree is None:
        note = f"Field seen, but not as a degree: {seen}"
        return Match("degree", "partial", note, related.url)
    if leveled and related:
        page = "" if related.url == leveled[0].url else f" ({related.url})"
        note = f"Right degree, field only seen elsewhere: {str(leveled[0])[:160]} / {seen}{page}"
        return Match("degree", "partial", note, leveled[0].url)
    if related:
        other = related.kind == "education" and any(_has_level(related.text, v) for v in _LEVELS)
        gap = "it is a different degree" if other else "the degree asked for is not stated"
        return Match("degree", "partial", f"Field matches, {gap}: {seen}", related.url)
    return Match("degree", "unknown")


def _employer(facts: list[_Fact], c: Criteria) -> Match:
    jobs = [f for f in facts if f.kind in ("employment", "affiliation") and f.org]
    at = [f for f in jobs if any(org_named(f.org, e) for e in c.employers)]
    for f in at:
        if f.current:
            return Match("employer", "met", str(f), f.url)
    for f in at:
        return Match("employer", "partial", f"{_past(f)}: {f}", f.url)
    broader = next((f for f in jobs if orgs_overlap([f.org], c.employers)), None)
    if broader:
        return Match("employer", "partial", f"{_SHORTER}: {broader}", broader.url)
    now = next((f for f in jobs if f.current and f.kind == "employment"), None)
    if now:
        return Match("employer", "mismatch", f"Listed elsewhere: {now}", now.url)
    return Match("employer", "unknown")


def _in_place(f: _Fact, place: str) -> Status:
    want, city = _place(place), _place(f.city)
    want = STATE_NAMES.get(want, want)
    parts = {fold(f.region), *(_place(r) for r in f.region.split(","))}
    states = {STATE_NAMES.get(p, p) for p in parts} & set(US_STATES)
    # Region codes repeat across countries: MI is Michigan, and Milan.
    state = f.country in ("", "us") and want in states
    if want in US_STATES and want not in CITY_AND_STATE:
        # Kansas City is in Missouri, so a state's name in the city field proves nothing alone.
        return "met" if state or (city == want and not states) else "unknown"
    if f" {want} " in f" {city} ":
        return "met"
    if state:
        return "met" if want == "new york" and city in NYC_BOROUGHS else "partial"
    if want in parts and want not in US_STATES:
        return "met"
    if want == COUNTRIES.get(f.country) or want == f.country:
        return "met"
    if not f.country and not f.region and want == CITY_COUNTRIES.get(city):
        return "met"
    return "unknown"


def _location(facts: list[_Fact], c: Criteria) -> Match:
    placed = [f for f in facts if f.city or f.region or f.country]
    best: Match | None = None
    for f in sorted(placed, key=lambda f: not f.current):
        verdicts = {_in_place(f, place) for place in c.locations}
        if "met" in verdicts and f.current:
            return Match("location", "met", str(f), f.url)
        if verdicts & {"met", "partial"} and best is None:
            where = "there" if "met" in verdicts else "elsewhere in the state"
            note = f"Now {where}" if f.current else f"{_past(f)}, {where}"
            best = Match("location", "partial", f"{note}: {f}", f.url)
    if best:
        return best
    # A country code we cannot name may still be the country asked for.
    named = [f for f in placed if not f.country or f.country in COUNTRIES]
    now = next((f for f in named if f.current), None)
    if now:
        return Match("location", "mismatch", f"Listed elsewhere: {now}", now.url)
    return Match("location", "unknown")


_SELF = r"(?:i am|i m|she is|he is)"
_ROLE = r"(?:computer|software|data|clinical|medical|research|american|born|doctoral|graduate)"
_PERSON = (
    r"(?:\w+(?:ologist|icist)|scientist|economist|artist|journalist|researcher|engineer|developer"
    r"|designer|writer|author|scholar|student|professor|doctor|physician|nurse|lawyer|founder"
    r"|entrepreneur|academic|postdoc|phd|ph d|woman|man|person|citizen|immigrant|refugee"
    r"|national(?! (?:university|academy|institute)))"
)
_KIN = (
    r"(?:my|our|his|her|their|the|a|an|who|whose|not|nobody|mother|father|parents|family|study"
    r"|studies|studied)"
)
_BORN = r"(?:born and raised|born|raised)"
_BETWEEN = (
    r"(?: (?!(?:and|to|but|of|for|with|near|before|after|during|while|when|where|not|a|an|the"
    r"|that|who|my|our|i)\b)\w+){0,4}"
)


def _self_described(sentence: str, term: str) -> bool:
    """The person says it of themselves: "I am a Vietnamese psychologist", "Born in Hue, Vietnam".

    Not a subject ("I study Vietnamese American families") and not a relative ("My mother was
    born in Vietnam"). Anything unclear is left to the weaker "mentioned" verdict.
    """
    t, words = re.escape(fold(term)), fold(sentence)
    opening = r"(?:(?:first|second|generation|proud|ethnic|ethnically|originally|also) )*"
    # What may follow, so "from Vietnam Airlines" and "Vietnamese refugee advocate" do not count.
    then = r"(?:and|but|who|with|from|by|born|living|based|currently|now|in|at|to|of|on|interested)"
    end = rf"(?: {then}\b|$)"
    patterns = [
        rf"\b{_SELF} {opening}(?:an? )?{opening}{t}(?: american)?{end}",
        rf"\b{_SELF} (?:originally )?from{_BETWEEN} {t}{end}",
        rf"\bi (?:come|came) from{_BETWEEN} {t}{end}",
        rf"^originally from{_BETWEEN} {t}{end}",
        rf"^(?:(?:(?!{_KIN}\b)\w+ ){{1,4}}(?:was|am|is) )?{_BORN} in{_BETWEEN} {t}\b(?! war)",
        rf"^(?:(?:(?!{_KIN}\b)\w+ ){{0,3}}(?:i|she|he) )?grew up in{_BETWEEN} {t}\b(?! war)",
    ]
    if fold(term) not in COUNTRIES.values():  # "a Vietnam researcher" is not from there
        role = rf"(?:{_ROLE} ){{0,3}}{_PERSON}(?: {_PERSON})*"
        patterns.append(rf"(?:^|\b{_SELF} )(?:an? )?{opening}{t} {role}{end}")
    return any(re.search(p, words) for p in patterns)


def _background(facts: list[_Fact], c: Criteria) -> Match:
    bios = [f for f in facts if f.kind == "bio"]
    for f in bios:
        for sentence in _sentences(f.text):
            if any(_self_described(sentence, t) for t in c.backgrounds):
                return Match("background", "met", f"Own biography: {sentence[:240]}", f.url)
    for f in facts:
        country = COUNTRIES.get(f.country, "")
        there = _names(country or f.org, c.backgrounds)
        if f.kind == "education" and there:
            return Match("background", "partial", f"Studied there: {f}", f.url)
    for f in facts:
        if f.kind in ("bio", "topic") and _names(f.text, c.backgrounds):
            said = _quote(f, lambda s: _names(s, c.backgrounds))[:200]
            note = f"Mentioned, could be a research topic: {said}"
            return Match("background", "partial", note, f.url)
    return Match("background", "unknown")


def _keyword(facts: list[_Fact], c: Criteria) -> Match:
    for f in facts:
        if _mentions(f"{f.text} {f.org}", c.keywords):
            said = _quote(f, lambda s: _mentions(s, c.keywords))
            return Match("keyword", "met", said[:300], f.url)
    return Match("keyword", "unknown")


_JUDGES: dict[str, Callable[[list[_Fact], Criteria], Match]] = {
    "school": _school,
    "degree": _degree,
    "employer": _employer,
    "location": _location,
    "background": _background,
    "keyword": _keyword,
}


def judge(entity: Entity, c: Criteria) -> Person:
    facts = _flag_outdated([f for h in entity.hits for f in _facts(h)])
    return Person(entity, [_JUDGES[name](facts, c) for name in c.names()])


# --- planning and retrieval -------------------------------------------------------------------


def _any(field_name: str, values: Iterable[str]) -> str:
    return "(" + " OR ".join(f"{field_name}:{solr_phrase(v)}" for v in values) + ")"


def registry_clauses(c: Criteria) -> dict[str, str]:
    clauses: dict[str, str] = {}
    if c.schools:
        clauses["school"] = _any("affiliation-org-name", c.schools)
    if c.fields:
        parts = []
        for value in c.fields:
            words = fold(value).split()
            parts.append(f"text:{_stem(words[0])}*" if len(words) == 1 else
                         f"text:{solr_phrase(value)}")  # fmt: skip
        clauses["degree"] = "(" + " OR ".join(parts) + ")"
    if c.employers:
        clauses["employer"] = _any("affiliation-org-name", c.employers)
    if c.locations:
        clauses["location"] = _any("text", c.locations)
    if c.backgrounds:
        clauses["background"] = _any("text", c.backgrounds)
    if c.keywords:
        clauses["keyword"] = _any("text", c.keywords)
    return clauses


def plan_registry(c: Criteria) -> list[list[str]]:
    """Query levels: everything together first, then with one, two, ... criteria dropped."""
    clauses = list(registry_clauses(c).values())
    levels: list[list[str]] = []
    budget = MAX_REGISTRY_QUERIES
    for size in range(len(clauses), min(2, len(clauses)) - 1, -1):
        if size == 0 or budget <= 0:
            break
        level = [" AND ".join(combo) for combo in combinations(clauses, size)][:budget]
        budget -= len(level)
        levels.append(level)
    return levels


def _search_orcid(src: Orcid, c: Criteria, max_records: int) -> tuple[list[Hit], list[SearchStep]]:
    steps: list[SearchStep] = []
    ranked: list[str] = []  # closest matches first

    def ask(query: str) -> tuple[str, int | None, list[str], str]:
        try:
            found, ids = src.search_ids(query, ROWS_PER_QUERY)
        except (SourceError, ValueError) as exc:
            return query, None, [], str(exc)
        return query, found, ids, ""

    with ThreadPoolExecutor(max_workers=RECORD_WORKERS) as pool:
        for level in plan_registry(c):
            fresh: dict[str, tuple[int, int]] = {}  # id -> (queries matched, narrowest query)
            for query, found, ids, note in pool.map(ask, level):
                steps.append(SearchStep(src.name, query, found, len(ids), note))
                for i in ids:
                    if i not in ranked:
                        times, narrowest = fresh.get(i, (0, found or 0))
                        fresh[i] = (times + 1, min(narrowest, found or 0))
            ranked += sorted(fresh, key=lambda i: (-fresh[i][0], fresh[i][1]))
            if len(ranked) >= max_records:
                break
        chosen = ranked[:max_records]
        failures: list[str] = []

        def open_record(ref: str) -> Hit | None:
            if len(failures) >= MAX_FAILED_RECORDS:
                return None
            try:
                return src._fetch(ref)
            except Exception as exc:  # one malformed record must not lose the others
                failures.append(str(exc) if isinstance(exc, SourceError) else type(exc).__name__)
                return None

        hits = [h for h in pool.map(open_record, chosen) if h]
    note = f"{len(ranked)} possible people; opened {len(chosen)} records, {len(hits)} readable"
    if failures:
        note += f"; {len(failures)} failed ({failures[0]})"
        if len(failures) >= MAX_FAILED_RECORDS:
            note += ", stopped early"
    steps.append(SearchStep(src.name, "open full records", len(ranked), len(hits), note))
    return hits, steps


def _search_openalex(src: OpenAlex, c: Criteria) -> tuple[list[Hit], list[SearchStep]]:
    """Authors whose papers list both the school and the employer."""
    if not (c.schools and c.employers):
        note = "skipped: only useful with both a school and an employer"
        return [], [SearchStep(src.name, "", None, 0, note)]
    hits: dict[str, Hit] = {}
    steps: list[SearchStep] = []
    for employer in c.employers[:MAX_OPENALEX_EMPLOYERS]:
        label = f"papers listing {c.schools[0]} and {employer}"
        try:
            ids = [src.institution_id(c.schools[0]), src.institution_id(employer)]
            known = [i for i in ids if i]
            if len(known) < len(ids):
                steps.append(SearchStep(src.name, label, 0, 0, "institution not in OpenAlex"))
                continue
            found, authors = src.authors_at_all(known, limit=100)
        except (SourceError, ValueError) as exc:
            steps.append(SearchStep(src.name, label, None, 0, str(exc)))
            continue
        steps.append(SearchStep(src.name, label, found, len(authors)))
        for h in authors:
            hits.setdefault(h.url, h)
    return list(hits.values()), steps


def web_queries(c: Criteria) -> list[str]:
    """Plain-language queries for semantic people search, most specific first.

    Background is left out: a semantic search for it would match names. It is judged afterwards.
    """
    degree = {"phd": "PhD", "masters": "master's degree", "bachelors": "bachelor's degree"}
    study = " in ".join(x for x in (degree.get(c.degree or "", ""), *c.fields[:1]) if x)
    parts = {
        "degree": study,
        "school": f"studied at {c.schools[0]}" if c.schools else "",
        "employer": f"works at {c.employers[0]}" if c.employers else "",
        "location": f"based in {c.locations[0]}" if c.locations else "",
        "keyword": c.keywords[0] if c.keywords else "",
    }
    present = {k: v for k, v in parts.items() if v}
    if not present:
        return []
    queries = [", ".join(present.values())]
    for drop in ("employer", "location"):
        if drop in present and len(present) > 1:
            queries.append(", ".join(v for k, v in present.items() if k != drop))
    return queries[:MAX_EXA_QUERIES]


def _search_exa(src: BaseSource, c: Criteria, limit: int) -> tuple[list[Hit], list[SearchStep]]:
    hits: dict[str, Hit] = {}
    steps: list[SearchStep] = []
    for query in web_queries(c):
        outcome = src.run(SourceQuery(person=None, description=query, limit=limit))
        note = "" if outcome.status == "ok" else outcome.footer.split(": ", 1)[1]
        steps.append(SearchStep(src.name, query, None, len(outcome.hits), note))
        for h in outcome.hits:
            hits.setdefault(h.url, h)
        if outcome.status == "missing_key":
            break
    return list(hits.values()), steps


def _without_searched_orgs(h: Hit, c: Criteria) -> Hit:
    """Everyone found shares the school or employer searched for, so it cannot confirm identity."""
    searched = [*c.schools, *c.employers]
    orgs = [o for o in h.payload.get("orgs") or [] if not orgs_overlap([o], searched)]
    return replace(h, payload={**h.payload, "orgs": orgs})


def find_people(
    criteria: Criteria,
    *,
    limit: int = 30,
    max_records: int = MAX_RECORDS,
    registry: dict[SourceName, BaseSource] | None = None,
) -> PeopleResult:
    reg = registry if registry is not None else SOURCES
    jobs: list[tuple[SourceName, Callable[[], tuple[list[Hit], list[SearchStep]]]]] = []
    orcid, openalex, exa = (
        reg.get(n) for n in (SourceName.ORCID, SourceName.OPENALEX, SourceName.EXA)
    )
    if isinstance(orcid, Orcid):
        jobs.append((orcid.name, lambda: _search_orcid(orcid, criteria, max_records)))
    if isinstance(openalex, OpenAlex):
        jobs.append((openalex.name, lambda: _search_openalex(openalex, criteria)))
    if exa is not None:
        jobs.append((exa.name, lambda: _search_exa(exa, criteria, limit)))

    def isolated(
        job: tuple[SourceName, Callable[[], tuple[list[Hit], list[SearchStep]]]],
    ) -> tuple[list[Hit], list[SearchStep]]:
        name, run = job
        try:
            return run()
        except Exception as exc:  # a malformed answer from one source must not lose the others
            return [], [SearchStep(name, "", None, 0, f"error: {type(exc).__name__}")]

    with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as pool:
        results = list(pool.map(isolated, jobs))
    hits = [_without_searched_orgs(h, criteria) for found, _ in results for h in found]
    people = [judge(e, criteria) for e in resolve_identity(hits)]
    # One weak signal among several criteria is noise, not a candidate.
    floor = 1.0 if len(criteria.names()) > 1 else STATUS_POINTS["partial"]
    kept = [p for p in people if sum(max(STATUS_POINTS[m.status], 0) for m in p.matches) >= floor]
    kept.sort(key=lambda p: (-p.score, -p.met, p.entity.display_name))
    steps = [s for _, found in results for s in found]
    return PeopleResult(criteria, kept[:limit], steps, not_shown=max(0, len(kept) - limit))
