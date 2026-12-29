# Decisions

Append-only. Each entry states the decision, the evidence behind it, and the alternatives that were
rejected. Read this before changing the design: most things that look like missing features are
decisions that were made deliberately, usually for a reason recorded here.

Dates are the date the decision was made. Decisions 1 to 13 were made on 2026-10-14 in the design
session; the earlier dated ones are carried forward from the prior research and are included because
they still bind.

---

## D1. Personal tool first, with a product-safe core

**2026-10-14.** Build for personal use, but make the two pieces a product would keep (cited
retrieval, consented directory schema) the centre of the design, so shipping later is an addition
rather than a rewrite.

**Because:** personal use and shipped product are two different legal objects. Personal retrieval
for one's own networking creates no stored database and has no users. A shipped product is a data
controller with deletion obligations. Building the product-safe core now means the fork costs
nothing later.

**Rejected:** build the product first (wrong risk order, and the product needs an audience that does
not exist yet); build a throwaway personal script (would be rewritten entirely on the first product
attempt).

---

## D2. Engine-first, both planners on one engine

**2026-10-14.** Build the shared retrieval engine (sources, normalizer, resolver, MCP surface) and
put both query planners on top: depth (dossier about one person) and breadth (discovery of people
matching a description).

**Because:** the two planners differ only in query construction and result shaping. Building either
one alone would duplicate the sources, the normalizer, and the cache.

**Rejected:** depth only (the more compelling demo, but it strands the discovery use case that
prompted the project); breadth only.

---

## D3. Two packages, `core/` and `instrument/`, separated by process and enforced by test

**2026-10-14.** Official-API retrieval and scraping live in different packages, run in different MCP
servers, and `core/` must pass its own tests with `instrument/` deleted. A boundary test asserts `core/`
never imports `instrument/`, and packaging excludes `instrument/` from the wheel.

**Because:** a comment saying "do not use scrapers here" survives exactly until the first time a
scraper is convenient. This is a mechanical guarantee, which is the only kind that holds.

**Rejected:** one package with a `sources/scrapers/` subdirectory and a naming convention (decays);
a config flag (a flag is one merge away from being wrong).

---

## D4. No person database. A TTL cache of raw provider responses is the only persistence.

**2026-10-14.** Person-shaped data exists in memory for the duration of a query and is never
written. The only table is `http_cache`.

**Because:** the stored-scraped-people-database is the Proxycurl path, and it ends in a lawsuit
regardless of data quality. A cache of raw responses with a TTL is not a database of people, and it
is also the quota-protection mechanism.

**Rejected:** a Mongo or SQLite person table for "just caching" (it becomes the product's data
model by default); no cache at all (burns quota on repeat queries and has no 429 fallback).

**Amended 2026-10-17 (see D22):** one narrow exception. A caller-requested local export of a single
rendering (`python -m core page ... --out <path>`) may be written. The engine never tracks, indexes,
updates or re-reads such files; they are the caller's documents. Without `--out`, nothing
person-shaped is written.

---

## D5. `Claim.source_url` is required and has no default

**2026-10-14.** The citation invariant is enforced by the type system. There is no way to construct
a claim without a source URL. The assembler additionally drops any field for which no
`(value, source_url)` pair exists, rather than emitting a guess.

**Because:** it makes uncited output unconstructable rather than a bug to catch in review. The same
approach is what gave the prior finder its "no stored phone number" property.

**Rejected:** an optional source URL with a lint rule (lint is advisory); a post-hoc validator
(catches it late, and the assembler is where guesses would be introduced).

---

## D6. Exa `category:"people"` is the spine source

**2026-10-14.** Exa's people vertical is the primary retrieval source for both planners.

**Because:** it is the only evaluated source that returns a structured *person entity* (name,
location, `workHistory[]`, `educationHistory[]`, `research` with hIndex and notable works) rather
than a page or a link. It reads the public web rather than a proprietary scraped database, so the
sourcing is materially cleaner than a LinkedIn reseller. It costs $0.004/call and sits inside the
$10/month resetting credit, so at personal volume it is free.

**Rejected:** Apollo, PDL, RocketReach (stored people databases, and D4 forbids the model);
LinkedIn resellers (see D11); Google Programmable Search (see D8).

---

## D7. TinyFish is the default news route, not Exa news

**2026-10-14.** News retrieval defaults to TinyFish at $0.00/call, with Exa `category:"news"` at
$0.007/call as the fallback.

**Because:** free is free. Where two sources return the same thing, the cheaper one is the default
and the other is the fallback.

**Rejected:** Exa news as default (it becomes the fallback, so it is still implemented, just not
first).

---

## D8. Google Programmable Search is dropped

**2026-10-14.** The `pse` source from the prior Windows build is not carried forward. The vault
playbook's step 1, which depends on it, is now wrong.

**Because:** Google Programmable Search is closed to new customers and is discontinued
2027-01-01. Exa's people vertical covers the same discovery need with structured output and better
sourcing.

**Rejected:** keeping `pse` as a legacy path (a dead API is not a fallback, it is a failure that
looks like a feature).

---

## D9. Meta Muse and the Meta Model API are rejected

**2026-10-14.** Verified against live Meta documentation, not against prior notes.

**Because:** Muse is a model family, not a content index. It cannot search for people. Its
`web_search` grounding is a generic web retrieval tool at roughly $0.0025/query with no people
vertical and no structured person entity, which is strictly worse per unit of person signal than Exa
(free, structured, people-specific) or TinyFish (free, news). As a synthesis brain, Muse Spark 1.3
costs $1.25/M input and $4.25/M output to do work the calling agent already does at zero marginal
cost. The Contributor tier is disqualified outright because Meta may train on prompts and
completions, which conflicts directly with the standing rule against uploading contact information
to external AI services.

**Rejected:** Muse as a retrieval source; Muse as a synthesizer; Muse Contributor tier.

**Caveat for anyone revisiting:** Meta's docs state $2.50 per 1,000 searches while a third-party
tracker reports $0.00825/query; these do not reconcile. Also, Muse Code is a terminal agent, not a
callable model. Full detail in `research/03-source-evaluation.md` and section 11 of the master spec.

---

## D10. Apify is an instrument, never a read path

**2026-10-13.** Apify actors may be used by the operator for research. They are never called by
`core/`.

**Because:** Apify's General Terms and Conditions supply infrastructure only, disclaim liability for
how the service is used, cap liability at 12 months of fees or $1,000, and make a user who breaches
a third-party right "fully liable." Buying a call through Apify moves the work, not the exposure.
The stated-ToS review, the GDPR and Decree 13 analysis, and the LinkedIn contract question all stay
with the user.

**Rejected:** Apify as a core source. Note also that Apify pricing moved to pay-per-event on
2026-10-01 and LinkedIn people-search actors run $4 to $25 per 1,000 profiles, with residential
proxy bandwidth billed separately at roughly $7 to $8 per GB.

---

## D11. treg is an instrument, and every treg call must pin the provider

**2026-10-14.** treg is not a data owner. Its LinkedIn and Instagram/Facebook endpoints route
through scraping vendors (Bright Data, Apify, HarvestAPI, ContactOut, Enrichlayer, ScrapeCreators)
and it inherits their legal risk. Where it is used at all, in the instrument layer for X and Reddit,
the provider is pinned explicitly.

**Because:** routing is per call, so one key can silently land on a vendor with a weaker consent
posture, and there is no published retention policy and no single controller to serve a deletion
request. Separately, **routed misses are billed too**: the default `X-Treg-Route-Max-Cost` is
$1/call, so an unpinned route charges for failures.

**Rejected:** treg for LinkedIn or Meta person lookups (the 114 LinkedIn endpoints route mostly
through scrapers, and the last vendor that did this at scale was sued and shut down).

---

## D12. Facebook and WhatsApp have no route. The consented directory is the only path.

**2026-10-14.** No Facebook source is implemented. No WhatsApp source exists. Instagram handles are
obtainable only for professional accounts and only in the instrument layer.

**Because:** the Graph API has no arbitrary-person content search; it is for pages you manage. No
public API returns Facebook or WhatsApp handles, and no scraper does so reliably. The one fact that
frames the entire project: **Facebook, WhatsApp, and Instagram handles only ever come from the
person.** That makes the consented directory, where the person supplies their own detail, not a
compliance compromise but the only route to a complete record.

**Rejected:** logged-in automation (prohibited under Meta v. Bright Data reasoning about logged-in
ToS, and blocked technically); logged-out scraping of public data (not a contract breach per that
case, but Meta blocks it, and the fetch patterns are hostile to maintain).

---

## D13. Stack: Python 3.13, uv, pydantic v2, httpx, FastMCP, ruff, mypy, pytest, respx, SQLite

**2026-10-14.** As listed in section 12 of the master spec.

**Because:** chosen for cost and currency, per the direction that the 2021 Alias stack is too old to
copy. FastMCP 3.x is the most-adopted Python MCP framework, so the protocol layer is not
hand-rolled. respx mocks httpx at the transport layer, so every source is testable without network.

**Retracted:** the prior build's "stdlib only, no dependencies, Python 3.10+" recommendation. It
bought a zero-install story at the cost of hand-rolled JSON-RPC, hand-rolled HTTP retries, and no
type checking on the one invariant that matters. That trade does not survive contact with a real
codebase.

**Rejected:** staying on the stdlib; Node/TypeScript (the V1 engine belongs in Python because the
surviving prior art and the user's other tooling are Python, and the instrument layer arrives mostly
as prebuilt MCP servers).

---

## D14. Port the job crawler's patterns, not its code. No MongoDB.

**2026-10-14.** The source registry, the normalize/dedupe/rank layer, and the Docker image pattern
come from `Discord-Job-Crawl-Server/`. The code does not.

**Because:** the crawler's Mongo service is 14 exported functions doing what one SQLite table does
here, and D4 forbids a person collection anyway. Running a database server for a cache is
infrastructure without a reason. The patterns that survive translation are the module contract
(`availableScrapers` becomes `SOURCES`), the normalize-then-dedupe pipeline, and the MODE-driven
container.

**Rejected:** porting the crawler wholesale; adopting Mongo; adopting puppeteer-extra and the
stealth plugin in the core (they belong to the instrument layer, if anywhere).

---

## D15. A merge into one Entity requires corroboration from two independent sources

**2026-10-14.** Name alone never merges two people.

**Because:** name collision is the dominant failure mode in people search, and a false merge is far
worse than a duplicate. A false merge puts one person's publication next to another person's
employer and cites both, which is exactly the failure that makes an output untrustworthy. Matching
signals ranked strongest first: ORCID, GitHub login, a shared personal domain, exact email
local-part match, name plus a corroborating org, name alone.

**Rejected:** fuzzy name matching with a similarity threshold (the standard approach, and the one
that produces confidently wrong merges).

---

## D16. The repository lives outside the Obsidian vault

**2026-10-14.** At `people-finder/`.

**Because:** keys must never be in the vault, and code inside a vault invites note-sync, backup, and
search tooling to touch it. The prior build's open question was whether the finder should move under
vault tooling; the answer is no.

---

## D17. LinkedIn in the instrument layer uses `stickerdaniel/linkedin-mcp-server`

**2026-10-14.** Chosen over the alternatives surveyed in `research/04-github-landscape.md`.

**Because:** it is Apache-2.0, maintained, and exposes the operations that matter
(`search_people` by keyword, location, connection degree, and current company; `get_person_profile`;
`get_company_employees`), with cookie import via `--import-from-browser` or `--login`. The
alternative LinkedIn tools are stale (last pushed 2022 to 2024), unlicensed, or a direct repeat of
the Proxycurl mistake.

**Note:** it is a scraper regardless of any "official API" framing, which is precisely why it lives
in `instrument/` and why D3 exists.

---

## D18. Source degradation is per-source isolation, and unavailable sources are named

**2026-10-14.** A failing source returns `[]` and never propagates. A missing key reports
`unavailable` in `list_sources` and appears in the output footer.

**Because:** silent absence is the failure mode that makes a thin dossier look like a complete one.
The worst outcome is not a failed lookup, it is a user believing a two-field dossier is the whole
record.

**Rejected:** fail-fast on any source error (one flaky free API would take down every query); silent
skipping (indistinguishable from "no results found").

---

## D19. Shortlists expire 90 days after the outreach cycle unless the person replied

**2026-10-13.** Carried forward from the prior build's encoded boundaries.

**Because:** it bounds retention without requiring a policy document, and it matches the workflow
the tool exists to serve (an outreach campaign has a natural end).

---

## D20. Discovery only. Never auto-connect, never auto-send.

**2026-10-12.** Carried forward and not revisited.

**Because:** auto-connect and auto-DM on LinkedIn is both the behaviour that gets accounts banned
and the exact behaviour LinkedIn litigates. The tool finds people and evidence about them; a human
decides what to do with that.

**Rejected:** auto-connect or auto-DM with a rate limit (a rate limit is not a defence, and the
behaviour is the harm).

---

## D21. Follow is pull-based over a user-owned watchlist

**2026-10-17.** `whats_new` (CLI `whats-new`, MCP `whats_new`) computes "what's new since a date" on
request, for people given inline or in a TOML watchlist the caller owns. Results split into
`published` (a provider publication date on or after `since`) and `newly_observed` (only an
observation date, such as GDELT `seendate`, or no usable date).

**Because:** "Google Alerts for your favorite people" was the 2021 Alias pitch and the most useful
part of it, but polling and stored profiles would break the roadmap's no-background-runs rule and
D4. Mixing observation dates with publication dates would report old items as new.

**Rejected:** a scheduler inside the engine (the caller schedules); storing a watchlist or "last
seen" cursor in the cache (person-shaped state); treating GDELT dates as publication dates.

---

## D22. Pages are renderings, not records

**2026-10-17.** The footprint page (`page` / `footprint_page`) renders a `Dossier` as Markdown and
returns it. Content in the dossier now includes works, repos and uploads fetched by the resolved
person's own identifiers (OpenAlex author, Semantic Scholar author, GitHub login, YouTube channel),
which are marked `match="identifier"` and carry full confidence.

**Because:** Alias's profile page was the right view and the wrong storage model. A rendering keeps
the view and stays inside D4, with the narrow export amendment recorded there.

**Rejected:** persisting pages (the product path stores only claimed, consented pages, outside this
engine); fetching content by name (a same-name stranger's papers would be attached).

Proposed but not decided: D23, an opt-in "ask my work" chat for claimed pages only
(`research/08-alias-revival-2026-10.md`).

---

## D24. The local page uses Claude's web search, and code never drives a signed-in social account

**2026-12-24.** `serve` runs a page on localhost. The local `claude` command turns a description into
traits and searches the open web with `WebSearch` and `WebFetch` only (no files, shell or connectors,
and social networks blocked). The tool then drops any link that never appeared in Claude's results
and re-reads every cited page before saying a quote was found. Social accounts come from the person's
own site, link page, GitHub or ORCID record. For anything else the page links to a name search that
the user opens in their own browser. Findings behind this: `research/09-sourcing-practice-2026-12.md`.

A quote is shown at one of three levels: it follows the person's name, it is on a page that names them
but may be about someone else, or it could not be confirmed. The rules are word lists and page order,
so they are sometimes wrong. `tests/test_layouts.py` scores them on ordinary pages in both directions:
38 of 53 true facts confirmed, the other 15 shown as "On the page", and 3 of 14 hard false ones
confirmed. Those pages are also the ones the rules were written with, so real mistakes are more common:
of 16 new hard cases a reviewer wrote, 10 are still confirmed, for example a speaker card with the role
above the name, or "is not a founder of". "Quote found" means open the page before relying on it.
Prefer keeping that balance over adding rules. D27 later adds a second check for what the words mean.

**Because:** the owner depends on those accounts, and LinkedIn forbids software that
scrapes or automates it, Meta's terms cover collection while signed in, and X bans scraping. A
language model also invents plausible links: in the first trial it guessed one X address and
misspelled one YouTube channel.

D26 later lets a Claude chat use the owner's own Chrome when they say so. This page and the MCP server
still never do.

**Rejected:** automating the owner's signed-in browser from code, or an MCP server that reuses a LinkedIn
session (account loss); username hunters such as Sherlock and Maigret (the same username is often a
different person, which D15 rules out); paid enrichment (leads with personal phones and emails).

---

## D25. People search lives in a Claude chat, with two searches per question

**2026-12-24.** The same search and profile as the local page are tools of the MCP server
(`search_people`, `person_content`), and the `people-finder` skill tells Claude how to call them, show
people and answer follow-ups. The page stays as another view of the same code.

Every question runs two web searches at once, one leaning on events and communities, one on work and
personal pages. Two entries become one person when they share a LinkedIn profile and the names agree.
Without one, the names must be spelled the same, accents included, no account may differ, and no second
person may fit. They then need a shared site or account made of their name, or a shared site, account or
cited page while no employer differs. Any other likely pair is
shown twice, each with a note. Accounts are also read from a cited page about the person and from data
a page keeps in its scripts, and those are never labelled as the person's own.

**Because:** three identical single searches found 11 different people and only one of them each time.
A chat already has follow-ups, needs no server to start, and is reachable from a phone through a
remote session.

**Rejected:** a separate product (it could not run on the owner's Claude plan, and would owe people
notice under privacy law); leaving the search to Claude in the chat (links it never saw could not be
dropped, and tests showed it redoing the search and trying to open LinkedIn).

---

## D26. A Claude chat may use the owner's Chrome when they say so, and three sources need no key

**2026-12-24.** The owner asked for their signed-in Chrome to be used, and for their accounts never to be
flagged as a bot. Those two pull apart, so the skill does it in steps. First Claude matches accounts with its
own web search, which uses none of the owner's accounts, for the first three people of a list or the one
person asked about. An account counts as matched only when the employer, their site, or both role and city
match.

**Changed by D29:** Google is no longer opened in the owner's Chrome.

The owner's Chrome is opened only when they ask or agree, for people they name, three per chat: one Google
results page, which covers every network, then a name search on Facebook, Threads or X for an account still
missing. LinkedIn is never opened, also when asked. Claude reads and never clicks, types, connects or
messages, and stops using Chrome once a page shows a security check. The MCP server and the local page still
never touch a signed-in account, so all of this lives in the skill's text and none of it in `core/`.

Zalo is no longer an account source: no live search ever found one, and a personal Zalo link is a phone
number.

Exa is asked through its free endpoint, which needs no key but refuses at random; it is asked twice at most,
and a refusal is named in the notes. One query describes the pages wanted and one the profiles, and the
second leaves out nationality, community, and the headline of a person to find similar ones to. The free
endpoint's answers are not cached, since they hold profile text. A YouTube channel's newest videos come from
its public feed. The web search also covers YouTube and the podcast directories.

**Because:** LinkedIn bans AI agents and extensions that read or automate the site
([help page](https://www.linkedin.com/help/linkedin/answer/a1341387)). Google's terms ban automated access
where its robots.txt disallows it, which includes its results pages, and allow action on the account
([terms](https://policies.google.com/terms)). Going slowly does not make either allowed. A first version
opened the sites themselves by default, up to 18 pages per search, which worked and was too much. The sites'
own results also held up to ten copies of a known person, which is why a name alone never counts.

**Cost:** Claude's own search finds the accounts of well-known people and misses many others, which the
Google page shows. Those stay a link or an offer.

**Risk that remains:** a page opened in the owner's Chrome is still automated use of their account, so the
skill says that before it starts.

**Rejected:** tricks that make automated reading look human, opening profiles one by one, and running this
from the headless search (no one watching, and web text could steer a signed-in browser).

---

## D27. A second Claude call decides whether the words prove the trait

**2026-12-28.** The page rules of D24 show that a quote is there and follows the person's name. They
cannot tell "is a founder" from "is not a founder". So each met trait they confirm goes, with the page's
title and the lines around the quote, to a new Claude call that has no tools and has not seen the search.
A partial match or a mismatch never counts as confirmed, so it is left alone. When the second call
does not agree, the claim is shown as "On the page". It never raises a claim, and when it fails or leaves
one out, that claim is lowered too.

The 16 hard cases named in D24 were never saved, so 16 new ones were written before the prompt. A separate
agent then wrote 48 more without seeing the prompt or this code (`tests/fixtures/second_check_cases.json`).
`tests/score_claims.py` scores both with the real model. Facts shown as confirmed, on 2026-12-28 in three
runs with Sonnet:

| Cases | Page rules alone | With the second check |
|---|---|---|
| Hard false, `HARD` | 16 of 16 | 0 to 1 of 16 |
| False, `FALSE` | 3 of 14 | 0 of 14 |
| False, held out | 19 of 24 | 0 of 24 |
| True, `TRUE` | 38 of 53 | 37 to 38 of 53 |
| True, held out | 23 of 24 | 23 of 24 |

**Because:** a wrong "confirmed" is the costliest mistake here, and word rules had stopped improving.

**Cost:** 8 to 10 seconds for about 60 claims, on the owner's plan. Real pages are messier than these, so
"Quote found" still means open the page before relying on it. The one still missed at times is a speaker
card with the role above the name.

**Rejected:** more word rules (each one also loses true facts); letting the chat judge (D25: it holds
more tools, and would read untrusted page text with them); and Haiku for this call, which was just as strict
on false facts but kept only 34 or 35 of the 53 true ones, fewer than the 35 this has to keep every time.

---

## D28. A work email is shown when its owner publishes it for contact, and never saved

**2026-12-28.** Every email used to be removed. The owner looks for people to write to, so one kind is now
shown: an address on the person's own site, on a page about them at the organization the address belongs to,
or on a paper's corresponding-author line. It must be made of their name (on their own site, an inbox such
as "hello" counts too), the page must offer it for contact, and a page that asks not to be contacted gives
none. A free-mail address counts only when it is offered for work. `core/contact.py` holds these rules.

It is shown with its page, next to a reminder to say where it was found and to ask before promoting anything.
It is never written to disk by this tool: pages are not cached, `CONTACT_FIELDS` still strips API answers
before they are, and the local page leaves it out of what the browser tab keeps. Claude Code's own transcript
of a chat does hold it.

**Because:** European law asks for the source of a contact at the first message, and Vietnam's rules want
consent before promotional email. An address published for contact is also the only kind that is surely
current and meant to be used.

**Rejected:** guessing addresses from a name and a company, data brokers, addresses from GitHub (its terms
bar using them for unsolicited email), and addresses written so that programs cannot read them. Phone numbers
stay removed.

An address that fits a second person on the page is not shown. Many staff pages refuse programs; those are not
read another way. The page is given as a link instead (`work_page`), for the owner to open.

---

## D29. Google is a link to click, and a school search ends with LinkedIn's Alumni filter

**2026-12-28.** This takes back part of D26. The skill no longer opens Google in the owner's Chrome: that
account also holds their mail, its results pages may not be read by programs, and Claude's own web search does
most of the same job. The Google link is given to click instead, and it comes first, since one page covers every
network. Facebook, Threads and X stay as they were: only when asked, three people per chat.

A request that names a school now ends with the address of the school's Alumni tab on LinkedIn and the filters
to pick. The registries know researchers, and no public source found so far filters graduates by field of
study and city. The owner opens it, and pastes back the names worth checking.

**Rejected:** opening the Alumni tab for them (LinkedIn bans it, D26), and paid people databases beyond one
test (D11).
