"""CLI: `uv run python -m core <dossier|discover|people|handle|page|whats-new|sources|serve>`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from core.api import (
    discover_json,
    dossier_json,
    find_handle_json,
    find_people_json,
    footprint_page_text,
    list_sources_json,
    people_brief,
    whats_new_from_file,
    whats_new_json,
)
from core.server import PORT, serve

PEOPLE_FLAGS = ("school", "field", "employer", "location", "background", "keyword")
IDENTIFIER_FLAGS = ("openalex", "semantic_scholar", "github", "youtube_channel")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # emoji in GitHub bios break cp1252 consoles
    parser = argparse.ArgumentParser(prog="people-finder")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dossier = sub.add_parser("dossier", help="cited dossier for one person")
    p_dossier.add_argument("person")
    p_dossier.add_argument("--org")
    p_dossier.add_argument("--location")
    p_dossier.add_argument("--limit", type=int, default=10)

    p_discover = sub.add_parser("discover", help="candidate people matching a description")
    p_discover.add_argument("description")
    p_discover.add_argument("--location")
    p_discover.add_argument("--org")
    p_discover.add_argument("--limit", type=int, default=20)

    p_people = sub.add_parser("people", help="who matches school, degree, employer, place, ...")
    for flag in PEOPLE_FLAGS:
        p_people.add_argument(f"--{flag}", dest=f"{flag}s", action="append", help="repeatable")
    p_people.add_argument("--degree", choices=["phd", "masters", "bachelors"])
    p_people.add_argument("--limit", type=int, default=30)
    p_people.add_argument("--brief", action="store_true", help="short text instead of JSON")

    p_handle = sub.add_parser("handle", help="public handles for one person")
    p_handle.add_argument("person")
    p_handle.add_argument("--platform")
    p_handle.add_argument("--org")

    p_page = sub.add_parser("page", help="Alias-style footprint page (Markdown), every item cited")
    p_page.add_argument("person")
    p_page.add_argument("--org")
    p_page.add_argument("--location")
    p_page.add_argument("--limit", type=int, default=10)
    p_page.add_argument("--out", help="write to this file instead of stdout (caller export)")

    p_new = sub.add_parser("whats-new", help="new items from followed people since a date")
    p_new.add_argument("--since", required=True, help="YYYY-MM-DD")
    p_new.add_argument("--watchlist", help="TOML file with [[person]] tables")
    p_new.add_argument("--name", help="one person, instead of a watchlist")
    for flag in IDENTIFIER_FLAGS:
        p_new.add_argument("--" + flag.replace("_", "-"), dest=flag)
    p_new.add_argument("--limit", type=int, default=10)

    sub.add_parser("sources", help="list sources and key status")

    p_serve = sub.add_parser("serve", help="the local page: describe people, get cards")
    p_serve.add_argument("--port", type=int, default=PORT)

    args = parser.parse_args(argv)
    if args.cmd == "serve":
        serve(args.port)
        return 0
    if args.cmd == "page":
        text = footprint_page_text(args.person, args.org, args.location, args.limit)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"wrote {args.out}")
        else:
            print(text, end="")
        return 0

    result: object
    if args.cmd == "dossier":
        result = dossier_json(args.person, args.org, args.location, args.limit)
    elif args.cmd == "discover":
        result = discover_json(args.description, args.location, args.org, args.limit)
    elif args.cmd == "people":
        values = {f"{flag}s": getattr(args, f"{flag}s") for flag in PEOPLE_FLAGS}
        if not (args.degree or any(values.values())):
            parser.error("people needs at least one criterion, for example --school")
        result = find_people_json(degree=args.degree, limit=args.limit, **values)
        if args.brief:
            print(people_brief(result))
            return 0
    elif args.cmd == "handle":
        result = find_handle_json(args.person, args.platform, args.org)
    elif args.cmd == "whats-new":
        if bool(args.watchlist) == bool(args.name):
            parser.error("whats-new needs exactly one of --watchlist or --name")
        if args.watchlist:
            result = whats_new_from_file(args.watchlist, args.since, args.limit)
        else:
            person = {"name": args.name} | {
                f: getattr(args, f) for f in IDENTIFIER_FLAGS if getattr(args, f)
            }
            result = whats_new_json([person], args.since, args.limit)
    else:
        result = list_sources_json()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
