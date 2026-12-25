# How people search is done in December 2026

Checked 2026-12-24. Most rankings come from vendors' own posts, so they are treated as claims.

| Practice or tool | What it does | Used here |
|---|---|---|
| X-ray search (`site:linkedin.com/in` in a search engine) | The standard sourcing technique; results are thinner since LinkedIn cut what Google indexes in 2024 ([100hires](https://100hires.com/linkedin-xray-search.html)) | Yes, in Claude's searches and as a link on the page |
| People search APIs (Exa, Juicebox, Lessie) | Lessie's own benchmark of 119 queries scores recruiting at Lessie 68.2, Juicebox 65.7, Exa 64.7, Claude Code 50.5 ([Lessie](https://lessie.ai/blog/ai-people-search-benchmark), [paper](https://huggingface.co/papers/2603.27476)) | Exa, through its free endpoint or a key |
| [stickerdaniel/linkedin-mcp-server](https://github.com/stickerdaniel/linkedin-mcp-server) (4,600 stars) | Drives a signed-in LinkedIn session | No, D24; a Claude chat may use the owner's Chrome for other sites when they say so, D26 |
| [Sherlock](https://github.com/sherlock-project/sherlock) (124,107), [Maigret](https://github.com/soxoj/maigret) (42,200) | Look for one username on many sites | No, D15 and D24 |
| [GPT Researcher](https://github.com/assafelovic/gpt-researcher) (31,316) | Several searches at once, then a cited report | Same pattern, plus a check of every quote |
| Contact finder extensions (Swordfish, RocketReach, Hunter) | Sell personal phones and emails | No, personal contact details are out of scope |

Platform rules:

- LinkedIn does not permit third-party software or extensions that scrape or automate the site, and
  restricts accounts that use them ([LinkedIn Help](https://www.linkedin.com/help/linkedin/answer/a1341387)).
- Meta's terms cover automated collection while signed in, and still apply when it fails
  ([Meta](https://developers.facebook.com/docs/development/terms-and-policies/automated-data-collection/)).
- X added a ban on scraping without written consent in 2023
  ([TechCrunch](https://techcrunch.com/2023/09/08/x-updates-its-terms-to-ban-crawling-and-scraping)).
  The current text at x.com/tos was not read directly.
