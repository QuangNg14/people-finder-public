"""ORCID public registry: self-published education, employment, and biography. Keyless.

The one free source that states degree, school, and employer as separate dated fields. Emails in a
record are never read. The public API is licensed for non-commercial use only.
"""

from __future__ import annotations

from typing import Any

from core.cache import TTL_PROFILE, TTL_SEARCH
from core.models import Hit, SourceName, SourceQuery
from core.sources.base import BaseSource, make_hit, register

API = "https://pub.orcid.org/v3.0"
JSON = {"Accept": "application/json"}
MAX_ROWS = 200


def solr_phrase(text: str) -> str:
    """Quote a user value for the Solr query, so it cannot add operators."""
    return '"' + " ".join(text.replace("\\", " ").replace('"', " ").split()) + '"'


def _year(value: dict[str, Any] | None) -> int | None:
    year = ((value or {}).get("year") or {}).get("value")
    return int(year) if year and str(year).isdigit() else None


def _affiliations(activities: dict[str, Any], section: str, key: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for group in (activities.get(section) or {}).get("affiliation-group") or []:
        for summary in group.get("summaries") or []:
            entry = summary.get(key) or {}
            org = entry.get("organization") or {}
            if not org.get("name"):
                continue
            address = org.get("address") or {}
            out.append(
                {
                    "org": org["name"],
                    "title": entry.get("role-title"),
                    "department": entry.get("department-name"),
                    "city": address.get("city"),
                    "region": address.get("region"),
                    "country": address.get("country"),
                    "start": _year(entry.get("start-date")),
                    "end": _year(entry.get("end-date")),
                }
            )
    return out


@register
class Orcid(BaseSource):
    name = SourceName.ORCID
    requires_key = False
    returns = "Self-published education, employment, biography, and keywords, with dates"

    def search_ids(self, query: str, rows: int = 100) -> tuple[int, list[str]]:
        """(total matches in the registry, ids returned). May raise; callers isolate."""
        data = self.http.get(
            self.name,
            f"{API}/search/",
            params={"q": query, "rows": min(rows, MAX_ROWS)},
            headers=JSON,
            ttl=TTL_SEARCH,
        ).json()
        ids = [r["orcid-identifier"]["path"] for r in data.get("result") or []]
        return int(data.get("num-found") or 0), ids

    def _search(self, q: SourceQuery) -> list[Hit]:
        if not q.person:
            return []  # free text matches paper titles, not people; core.people plans real queries
        tokens = q.person.split()
        query = f"family-name:{solr_phrase(tokens[-1])}"
        if len(tokens) > 1:
            query += f" AND given-names:{solr_phrase(tokens[0])}"
        if q.org:
            query += f" AND affiliation-org-name:{solr_phrase(q.org)}"
        _, ids = self.search_ids(query, rows=min(q.limit, 10))
        return [h for h in (self._fetch(i) for i in ids) if h]

    def _fetch(self, ref: str) -> Hit | None:
        orcid = ref.rstrip("/").rsplit("/", 1)[-1]
        data = self.http.get(
            self.name, f"{API}/{orcid}/record", headers=JSON, ttl=TTL_PROFILE
        ).json()
        person = data.get("person") or {}
        name = person.get("name") or {}
        given = (name.get("given-names") or {}).get("value") or ""
        family = (name.get("family-name") or {}).get("value") or ""
        full = (name.get("credit-name") or {}).get("value") or f"{given} {family}".strip()
        if not full:
            return None  # a private name means there is no public person to show
        activities = data.get("activities-summary") or {}
        education = _affiliations(activities, "educations", "education-summary")
        employment = _affiliations(activities, "employments", "employment-summary")
        current = [e for e in employment if e["end"] is None]
        keywords = (person.get("keywords") or {}).get("keyword") or []
        urls = (person.get("researcher-urls") or {}).get("researcher-url") or []
        return make_hit(
            self.name,
            "profile",
            f"https://orcid.org/{orcid}",
            full,
            "; ".join(f"{e['title'] or 'Role'} at {e['org']}" for e in current),
            {
                "name": full,
                "orcid": orcid,
                "education": education,
                "employment": employment,
                "orgs": [e["org"] for e in [*employment, *education]],
                "bio": (person.get("biography") or {}).get("content"),
                "keywords": [k["content"] for k in keywords if k.get("content")],
                "links": [u["url"]["value"] for u in urls if (u.get("url") or {}).get("value")],
            },
            ref,
        )
