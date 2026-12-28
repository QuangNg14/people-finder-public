"""Score the second check with the real model: `uv run python -m tests.score_claims [cases.json]`.

Not a test, since it asks Claude: about 80 short claims on the owner's plan. Run it after changing
the prompt, the excerpt, or the model. A file of other cases is scored instead of the ones here.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from core.ask import proven_claims
from core.evidence import check_evidence, excerpt
from core.finder import CLAIMS_PER_CHECK
from core.links import read_page
from tests.test_layouts import FALSE, FOOTER, HARD, PAGE_URL, TRAITS, TRUE


@dataclass(frozen=True, slots=True)
class Case:
    group: str
    layout: str
    name: str
    trait: str
    url: str
    html: str
    quote: str


def _own_cases() -> list[Case]:
    pages = [("true", page) for page in TRUE] + [("false", page) for page in FALSE]
    return [
        *(
            Case(group, layout, name, TRAITS[quote], url, html, quote)
            for group, (layout, name, url, html, quotes) in pages
            for quote in quotes
        ),
        *(Case("hard", n, who, trait, PAGE_URL, html, q) for n, who, trait, html, q in HARD),
    ]


def _file_cases(path: str) -> list[Case]:
    return [
        Case(str(c["true"]).lower(), *(c[k] for k in Case.__slots__[1:]))
        for c in json.loads(Path(path).read_text(encoding="utf-8"))
    ]


def main() -> None:
    cases = _file_cases(sys.argv[1]) if len(sys.argv) > 1 else _own_cases()
    passed, claims = [], []
    for case in cases:
        page = read_page(case.url, case.html + FOOTER)
        if check_evidence(case.name, case.quote, page) == "checked":
            passed.append(case)
            lines = excerpt(case.name, case.quote, page)
            claims.append(
                {"name": case.name, "trait": case.trait, "quote": case.quote, "excerpt": lines}
            )
    starts = range(0, len(claims), CLAIMS_PER_CHECK)
    with ThreadPoolExecutor() as pool:
        answers = pool.map(lambda i: proven_claims(claims[i : i + CLAIMS_PER_CHECK]), starts)
        proven = {start + i for start, answer in zip(starts, answers, strict=True) for i in answer}
    for group in dict.fromkeys(c.group for c in cases):
        every = sum(c.group == group for c in cases)
        before = [i for i, c in enumerate(passed) if c.group == group]
        after = [i for i in before if i in proven]
        print(f"{group}: {len(after)} of {every} confirmed, {len(before)} by the page rules alone")
        wrong = set(before) - set(after) if group == "true" else after
        for i in sorted(wrong):
            print(f"  {passed[i].layout}: {passed[i].trait} <- {passed[i].quote}")


if __name__ == "__main__":
    main()
