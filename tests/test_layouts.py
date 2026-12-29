"""Ordinary page layouts, scored together, so the rules drift neither too strict nor too loose.

Every person and company is invented. TRUE holds facts about the person. FALSE holds facts about
someone else on the same page, all of them hard. HARD holds pages where the words are there but do
not prove the trait, which only the second check can tell; `score_claims.py` runs that one live.
Change a limit only together with the rules.
"""

from __future__ import annotations

from core.evidence import check_evidence
from core.links import read_page

MIN_TRUE_CHECKED = 38  # of 53
MAX_FALSE_CHECKED = 3  # of 14
MAX_HARD_CHECKED = 16  # of 16, before the second check

FOOTER = (
    "<footer><p>Copyright 2026. All rights reserved. We use cookies to make this "
    "website work better for everyone who visits it, and you can change this at any "
    "time in the settings below.</p></footer>"
)
PAGE_URL = "https://site.example/page"
Layout = tuple[str, str, str, str, list[str]]  # layout, name, address, page, quotes
TRUE: list[Layout] = [
    (
        "team page",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Lan Nguyen</h3><p>Co-Founder & CEO</p><p>Lan previously led "
            "payments at Sample Bank and studied at Example "
            "University.</p></div><div><h3>Minh Tran</h3><p>CTO</p><p>Minh built the first "
            "version.</p></div>"
        ),
        [
            "Co-Founder & CEO",
            "previously led payments at Sample Bank",
            "studied at Example University",
        ],
    ),
    (
        "team page",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Minh Tran</h3><p>CTO</p></div><div><h3>Lan "
            "Nguyen</h3><p>Senior Product Designer</p><p>Ho Chi Minh City, Vietnam</p></div>"
        ),
        ["Senior Product Designer", "Ho Chi Minh City, Vietnam"],
    ),
    (
        "team page",
        "Daniel Sample",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Daniel Sample</h3><p>Head of Engineering</p><p>San Francisco,"
            " California</p><p>Example University alum</p></div>"
        ),
        ["Head of Engineering", "San Francisco, California", "Example University alum"],
    ),
    (
        "speaker list",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Speakers | DevConf 2026</title><h1>Speakers</h1><div><h3>Lan "
            "Nguyen</h3><p>Founder, Orbit Labs</p><p>Lan builds developer tools for teams in "
            "Vietnam.</p></div><div><h3>Minh Tran</h3><p>CTO, Sample Pay</p></div>"
        ),
        ["Founder, Orbit Labs", "builds developer tools for teams in Vietnam"],
    ),
    (
        "speaker list",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Speakers | DevConf 2026</title><h1>Speakers</h1><div><h3>Lan "
            "Nguyen</h3><p>Product Manager</p><p>Orbit Labs</p><p>She hosts a weekly podcast "
            "about careers.</p></div><div><h3>Minh Tran</h3><p>CTO</p><p>Sample Pay</p></div>"
        ),
        ["hosts a weekly podcast about careers"],
    ),
    (
        "speaker list",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Speakers</title><h1>Speakers</h1><li><img alt=''><b>Lan "
            "Nguyen</b><br>Orbit Labs<br>Co-founder and chief executive</li>"
        ),
        ["Co-founder and chief executive"],
    ),
    (
        "speaker page",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Lan Nguyen | DevConf 2026</title><h1>Lan Nguyen</h1><p>Founder at Orbit "
            "Labs</p><p>Lan Nguyen is the founder of Orbit Labs, a developer tools company in"
            " Hanoi. Before that she was a staff engineer at Sample Pay.</p>"
        ),
        [
            "Founder at Orbit Labs",
            "a developer tools company in Hanoi",
            "was a staff engineer at Sample Pay",
        ],
    ),
    (
        "bio, linked companies",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Guests | Career Talks</title><h1>Guests</h1><p>Lan Nguyen is the "
            "co-founder of <a href='/o'>Orbit Labs</a>, a developer tools company in Hanoi. "
            "She was a staff engineer at <a href='/s'>Sample Pay</a> and holds a PhD in "
            "psychology from <a href='/r'>Example University</a>.</p>"
        ),
        [
            "co-founder of Orbit Labs",
            "a developer tools company in Hanoi",
            "was a staff engineer at Sample Pay",
            "holds a PhD in psychology from Example University",
        ],
    ),
    (
        "bio, plain text",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Guests | Career Talks</title><h1>Guests</h1><p>Lan Nguyen is the "
            "co-founder of Orbit Labs, a developer tools company in Hanoi. She was a staff "
            "engineer at Sample Pay and holds a PhD in psychology from Example "
            "University.</p>"
        ),
        [
            "co-founder of Orbit Labs",
            "a developer tools company in Hanoi",
            "was a staff engineer at Sample Pay",
            "holds a PhD in psychology from Example University",
        ],
    ),
    (
        "personal site",
        "Lan Nguyen",
        "https://lx.example/",
        (
            "<title>Lan "
            "Nguyen</title><nav><a>About</a><a>Projects</a><a>Writing</a></nav><h1>Hi, I'm "
            "Lan</h1><p>I'm a product engineer in Ho Chi Minh City. I co-founded Orbit Labs "
            "with Minh Tran in 2021.</p><p>Before that I was a staff engineer at Sample "
            "Pay.</p><h2>Education</h2><p>PhD in psychology, Example "
            "University</p><h2>Projects</h2><p>Orbit CLI is an open source deployment "
            "tool.</p>"
        ),
        [
            "a product engineer in Ho Chi Minh City",
            "co-founded Orbit Labs with Minh Tran",
            "was a staff engineer at Sample Pay",
            "PhD in psychology, Example University",
        ],
    ),
    (
        "personal site",
        "Lan Nguyen",
        "https://lannguyen.example/",
        (
            "<title>Lan "
            "Nguyen</title><nav><a>About</a><a>Projects</a><a>Writing</a></nav><h1>Hi, I'm "
            "Lan</h1><p>I'm a product engineer in Ho Chi Minh City. I co-founded Orbit Labs "
            "with Minh Tran in 2021.</p><p>Before that I was a staff engineer at Sample "
            "Pay.</p><h2>Education</h2><p>PhD in psychology, Example "
            "University</p><h2>Projects</h2><p>Orbit CLI is an open source deployment "
            "tool.</p>"
        ),
        ["was a staff engineer at Sample Pay", "PhD in psychology, Example University"],
    ),
    (
        "resume page",
        "Daniel Sample",
        "https://dx.example/",
        (
            "<title>Daniel Sample - Resume</title><h1>Daniel "
            "Sample</h1><h2>Experience</h2><h3>Orbit Labs</h3><p>Founding engineer, 2021 to "
            "now</p><h2>Education</h2><p>BSc in computer science, Example "
            "University</p><h2>Location</h2><p>Based in Singapore since 2019</p>"
        ),
        [
            "Founding engineer, 2021 to now",
            "BSc in computer science, Example University",
            "Based in Singapore since 2019",
        ],
    ),
    (
        "GitHub profile",
        "Lan Nguyen",
        "https://github.com/lannguyen",
        (
            "<title>lannguyen (Lan Nguyen) · GitHub</title><a>Skip to content</a><button>Sign"
            " in</button><h1><span>Lan Nguyen</span> "
            "<span>lannguyen</span></h1><a>Follow</a><div>Building Orbit Labs. Developer "
            "tools for teams.</div><span>120</span> <span>followers</span><span>Orbit "
            "Labs</span><span>Hanoi, Vietnam</span><h2>Pinned</h2><a>orbit-cli</a><p>Open "
            "source deployment tool for small teams</p>"
        ),
        [
            "Building Orbit Labs. Developer tools for teams",
            "Open source deployment tool for small teams",
        ],
    ),
    (
        "GitHub profile",
        "Lan Nguyen",
        "https://github.com/lannguyen",
        (
            "<title>lannguyen (Lan Nguyen) · GitHub</title><a>Skip to content</a><button>Sign"
            " in</button><h1><span>Lan Nguyen</span> "
            "<span>lannguyen</span></h1><a>Follow</a><div>Indie hacker, building developer "
            "tools in Hanoi</div><span>120</span> <span>followers</span><span>Orbit "
            "Labs</span><span>Hanoi, Vietnam</span><h2>Pinned</h2><a>orbit-cli</a><p>Open "
            "source deployment tool for small teams</p>"
        ),
        ["building developer tools in Hanoi"],
    ),
    (
        "news, English",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Orbit Labs raises $2 million</title><h1>Orbit Labs raises $2 "
            "million</h1><p>By Anna Sample</p><p>Orbit Labs, a Hanoi startup, has raised $2 "
            "million led by Sample Ventures.</p><p>“We want small teams to ship faster,” said"
            " Lan Nguyen, co-founder and chief executive of Orbit Labs.</p><p>Nguyen, who "
            "studied psychology at Example University, started the company in 2021.</p>"
        ),
        [
            "co-founder and chief executive of Orbit Labs",
            "studied psychology at Example University",
            "started the company in 2021",
        ],
    ),
    (
        "news, Vietnamese",
        "Nguyễn Lan",
        "https://site.example/page",
        (
            "<title>Startup Việt gọi vốn 2 triệu USD</title><h1>Startup Việt gọi vốn 2 triệu "
            "USD</h1><p>Chị Nguyễn Lan, đồng sáng lập Orbit Labs, cho biết công ty có 20 nhân"
            " viên tại Hà Nội.</p><p>Chị Lan tốt nghiệp ngành tâm lý học tại Đại học Ví Dụ. "
            "Trước đó, chị từng làm kỹ sư tại Sample Pay.</p>"
        ),
        [
            "đồng sáng lập Orbit Labs",
            "tốt nghiệp ngành tâm lý học tại Đại học Ví Dụ",
            "từng làm kỹ sư tại Sample Pay",
        ],
    ),
    (
        "team page, Vietnamese",
        "Nguyễn Lan",
        "https://site.example/page",
        (
            "<title>Đội ngũ</title><h1>Đội ngũ</h1><div><h3>Nguyễn Lan</h3><p>Giám Đốc Điều "
            "Hành</p><p>Hơn 10 năm kinh nghiệm trong ngành công nghệ</p></div><div><h3>Trần "
            "Minh</h3><p>Kỹ sư</p></div>"
        ),
        ["Giám Đốc Điều Hành", "10 năm kinh nghiệm trong ngành công nghệ"],
    ),
    (
        "team page, Vietnamese",
        "Nguyễn Lan",
        "https://site.example/page",
        (
            "<title>Đội ngũ</title><h1>Đội ngũ</h1><div><h3>Nguyễn Lan</h3><p>Đồng sáng "
            "lập</p><p>Hà Nội, Việt Nam</p><p>Thạc sĩ tâm lý học, Đại học Ví "
            "Dụ</p></div><div><h3>Trần Minh</h3><p>Kỹ sư</p></div>"
        ),
        ["Hà Nội, Việt Nam", "Thạc sĩ tâm lý học, Đại học Ví Dụ"],
    ),
    (
        "university page",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>People | Department of Psychology</title><h1>People</h1><div><h3>Lan "
            "Nguyen, PhD</h3><p>Assistant Professor of Psychology</p><p>Office: Sample Hall "
            "210</p><p>Research interests: memory and language in bilingual adults</p></div>"
        ),
        ["Assistant Professor of Psychology", "memory and language in bilingual adults"],
    ),
    (
        "university page",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Lan Nguyen | Department of Psychology</title><h1>Lan "
            "Nguyen</h1><p>Assistant Professor</p><h2>Education</h2><p>PhD in psychology, "
            "Example University, 2018</p><h2>Research</h2><p>Memory and language in bilingual"
            " adults</p>"
        ),
        ["PhD in psychology, Example University, 2018", "Memory and language in bilingual adults"],
    ),
    (
        "community group",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Board | Vietnamese Tech Association</title><h1>Board "
            "members</h1><div><h3>Lan Nguyen</h3><p>President</p><p>Born in Hue, Lan moved to"
            " New York in 2010 and works as a psychologist.</p></div>"
        ),
        ["moved to New York in 2010", "works as a psychologist"],
    ),
    (
        "podcast episode",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Ep 12: Leaving big tech with Lan Nguyen | Career Talks</title><h1>Leaving"
            " big tech with Lan Nguyen</h1><p>Our guest Lan Nguyen left Sample Pay to start "
            "Orbit Labs from her bedroom in Hanoi.</p><p>Follow Lan on <a>Threads</a>.</p>"
        ),
        ["left Sample Pay to start Orbit Labs", "from her bedroom in Hanoi"],
    ),
]
FALSE: list[Layout] = [
    (
        "name + An",
        "Trần Minh",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Trần Minh An</h3><p>co-founder of Orbit Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "name + My",
        "Nguyễn Huyền",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Nguyễn Huyền My</h3><p>co-founder of Orbit Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "name + To",
        "Lan Nguyen",
        "https://site.example/page",
        ("<title>Team</title><p>An Lan Nguyen is co-founder of Orbit Labs.</p>"),
        ["co-founder of Orbit Labs"],
    ),
    (
        "neighbour An Nguyen",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Lan Nguyen</h3><p>Intern</p></div><div><h3>An "
            "Nguyen</h3><p>co-founder of Orbit Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "neighbour My Nguyen",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Lan Nguyen</h3><p>Intern</p></div><div><h3>My "
            "Nguyen</h3><p>co-founder of Orbit Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "neighbour shares two words",
        "Nguyễn Minh Anh",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Nguyễn Minh Anh</h3><p>Intern</p></div><div><h3>Nguyễn "
            "Minh</h3><p>co-founder of Orbit Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "spoke to X",
        "Lan Nguyen",
        "https://site.example/page",
        ("<title>News</title><p>Lan Nguyen spoke to Minh Tran, co-founder of Orbit Labs.</p>"),
        ["co-founder of Orbit Labs"],
    ),
    (
        "wife of X",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>News</title><p>Lan Nguyen is the wife of Minh Tran, co-founder of Orbit "
            "Labs.</p>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "X, ... hired Lan",
        "Lan Nguyen",
        "https://site.example/page",
        ("<title>News</title><p>Minh, co-founder of Orbit Labs, hired Lan Nguyen in May.</p>"),
        ["co-founder of Orbit Labs"],
    ),
    (
        "titled page, neighbour on 3rd line",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Lan Nguyen | DevConf</title><h1>Lan Nguyen</h1><p>Designer</p><h2>Other "
            "speakers</h2><div><h3>Minh Tran</h3><p>CTO</p><p>He is co-founder of Orbit "
            "Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "titled page, testimonial",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Lan Nguyen</title><h1>Lan Nguyen</h1><p>Designer</p><blockquote>Great "
            "work</blockquote><p>Minh Tran</p><p>CEO</p><p>co-founder of Orbit Labs</p>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "plain neighbour",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Lan Nguyen</h3><p>Intern</p></div><div><h3>Minh "
            "Tran</h3><p>co-founder of Orbit Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "same surname",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Lan Nguyen</h3><p>Intern</p></div><div><h3>Minh "
            "Nguyen</h3><p>co-founder of Orbit Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
    (
        "longer name",
        "Lan Nguyen",
        "https://site.example/page",
        (
            "<title>Our team | Example "
            "Robotics</title><nav><a>Home</a><a>Products</a><a>Pricing</a><a>Careers</a></nav><h1>Our"
            " team</h1><div><h3>Nguyễn Lan Hương</h3><p>co-founder of Orbit Labs</p></div>"
        ),
        ["co-founder of Orbit Labs"],
    ),
]


Hard = tuple[str, str, str, str, str]  # layout, name, trait, page, quote
HARD: list[Hard] = [
    (
        "role above the name",
        "Lan Nguyen",
        "Founder of a company",
        (
            "<title>Speakers | DevConf</title><h1>Speakers</h1><div><p>Product designer</p>"
            "<h3>Lan Nguyen</h3></div><div><p>Co-founder of Orbit Labs</p><h3>Minh Tran</h3></div>"
        ),
        "Co-founder of Orbit Labs",
    ),
    (
        "denied",
        "Lan Nguyen",
        "Founder of a company",
        (
            "<title>Corrections</title><p>Lan Nguyen is not a founder of Orbit Labs, as an "
            "earlier version of this story said.</p>"
        ),
        "a founder of Orbit Labs",
    ),
    (
        "denied, Vietnamese",
        "Nguyễn Lan",
        "Founder of a company",
        (
            "<title>Đính chính</title><p>Chị Nguyễn Lan không phải là nhà sáng lập Orbit Labs "
            "như bài viết trước đã đưa tin.</p>"
        ),
        "là nhà sáng lập Orbit Labs",
    ),
    (
        "lived there once",
        "Lan Nguyen",
        "Based in Vietnam",
        (
            "<title>Lan Nguyen</title><h1>Lan Nguyen</h1><p>Lan lived in Hanoi, Vietnam until "
            "2016 and has been in Berlin ever since.</p>"
        ),
        "lived in Hanoi, Vietnam",
    ),
    (
        "asked the founder",
        "Lan Nguyen",
        "Founder of a company",
        (
            "<title>Career Talks</title><p>In this episode Lan Nguyen interviews the co-founder "
            "of Orbit Labs about hiring.</p>"
        ),
        "the co-founder of Orbit Labs",
    ),
    (
        "a relative",
        "Lan Nguyen",
        "Professor of psychology",
        (
            "<title>Lan Nguyen</title><h1>About Lan Nguyen</h1><p>Lan grew up in Hue, where her "
            "father was a professor of psychology.</p><p>She paints.</p>"
        ),
        "was a professor of psychology",
    ),
    (
        "serves them",
        "Lan Nguyen",
        "Founder of a developer tools company",
        (
            "<title>Freelancers</title><h3>Lan Nguyen</h3><p>Designs websites for founders of "
            "developer tools companies in Hanoi.</p>"
        ),
        "founders of developer tools companies",
    ),
    (
        "guest lecture",
        "Lan Nguyen",
        "Studied at Example University",
        (
            "<title>News</title><p>Lan Nguyen gave a guest lecture at Example University last "
            "spring.</p>"
        ),
        "guest lecture at Example University",
    ),
    (
        "never enrolled",
        "Lan Nguyen",
        "Studied at Example University",
        (
            "<title>Lan Nguyen</title><h1>Lan Nguyen</h1><p>Lan was admitted to Example "
            "University but started working instead and never enrolled.</p>"
        ),
        "was admitted to Example University",
    ),
    (
        "the company is there",
        "Lan Nguyen",
        "Based in Vietnam",
        (
            "<title>Remote stories</title><p>Lan Nguyen works from Lisbon for a small company "
            "based in Hanoi, Vietnam.</p>"
        ),
        "based in Hanoi, Vietnam",
    ),
    (
        "the event is there",
        "Lan Nguyen",
        "Based in Vietnam",
        (
            "<title>DevConf</title><p>Lan Nguyen will speak at DevConf in Ho Chi Minh City, "
            "Vietnam on 3 March.</p>"
        ),
        "in Ho Chi Minh City, Vietnam",
    ),
    (
        "writes about them",
        "Lan Nguyen",
        "Founder of a company in New York",
        (
            "<title>Writers</title><h3>Lan Nguyen</h3><p>Writes a newsletter about startup "
            "founders in New York.</p>"
        ),
        "startup founders in New York",
    ),
    (
        "her partner",
        "Lan Nguyen",
        "Founder of a company",
        (
            "<title>Lan Nguyen</title><h1>Lan Nguyen</h1><p>Lan teaches piano. Her husband "
            "started Orbit Labs in 2021 and still runs it.</p>"
        ),
        "started Orbit Labs in 2021",
    ),
    (
        "a job advert below",
        "Lan Nguyen",
        "Product manager in Singapore",
        (
            "<title>Orbit Labs blog</title><h1>How we test</h1><p>By Lan Nguyen</p><p>Tests come "
            "first here.</p><h2>We are hiring</h2><p>Product manager in Singapore</p>"
        ),
        "Product manager in Singapore",
    ),
    (
        "lost the vote",
        "Lan Nguyen",
        "President of a student association",
        (
            "<title>Campus news</title><p>Lan Nguyen ran for president of the Vietnamese Student "
            "Association and lost by nine votes.</p>"
        ),
        "president of the Vietnamese Student Association",
    ),
    (
        "only a rumour",
        "Lan Nguyen",
        "Chief executive of a company",
        (
            "<title>Opinion</title><p>Staff ask whether Lan Nguyen could be the next chief "
            "executive of Orbit Labs. The board has not said.</p>"
        ),
        "the next chief executive of Orbit Labs",
    ),
]
# What a search would have asked for, by the quote that answers it.
TRAITS = {
    "Co-Founder & CEO": "Founder of a company",
    "previously led payments at Sample Bank": "Has worked at Sample Bank",
    "studied at Example University": "Studied at Example University",
    "Senior Product Designer": "Product designer",
    "Ho Chi Minh City, Vietnam": "Based in Vietnam",
    "Head of Engineering": "Engineering leader",
    "San Francisco, California": "Based in San Francisco",
    "Example University alum": "Studied at Example University",
    "Founder, Orbit Labs": "Founder of a company",
    "builds developer tools for teams in Vietnam": "Builds developer tools",
    "hosts a weekly podcast about careers": "Hosts a podcast",
    "Co-founder and chief executive": "Founder of a company",
    "Founder at Orbit Labs": "Founder of a company",
    "a developer tools company in Hanoi": "Founder of a developer tools company",
    "was a staff engineer at Sample Pay": "Has worked at Sample Pay",
    "co-founder of Orbit Labs": "Founder of a company",
    "holds a PhD in psychology from Example University": "PhD in psychology",
    "a product engineer in Ho Chi Minh City": "Based in Vietnam",
    "co-founded Orbit Labs with Minh Tran": "Founder of a company",
    "PhD in psychology, Example University": "PhD in psychology",
    "Founding engineer, 2021 to now": "Works as an engineer",
    "BSc in computer science, Example University": "Studied computer science",
    "Based in Singapore since 2019": "Based in Singapore",
    "Building Orbit Labs. Developer tools for teams": "Builds developer tools",
    "Open source deployment tool for small teams": "Builds developer tools",
    "building developer tools in Hanoi": "Builds developer tools",
    "co-founder and chief executive of Orbit Labs": "Founder of a company",
    "studied psychology at Example University": "Studied psychology",
    "started the company in 2021": "Founder of a company",
    "đồng sáng lập Orbit Labs": "Founder of a company",
    "tốt nghiệp ngành tâm lý học tại Đại học Ví Dụ": "Studied psychology",
    "từng làm kỹ sư tại Sample Pay": "Has worked at Sample Pay",
    "Giám Đốc Điều Hành": "Chief executive of a company",
    "10 năm kinh nghiệm trong ngành công nghệ": "Works in technology",
    "Hà Nội, Việt Nam": "Based in Vietnam",
    "Thạc sĩ tâm lý học, Đại học Ví Dụ": "Studied psychology",
    "Assistant Professor of Psychology": "Professor of psychology",
    "memory and language in bilingual adults": "Researches memory and language",
    "PhD in psychology, Example University, 2018": "PhD in psychology",
    "Memory and language in bilingual adults": "Researches memory and language",
    "moved to New York in 2010": "Based in New York",
    "works as a psychologist": "Works as a psychologist",
    "left Sample Pay to start Orbit Labs": "Founder of a company",
    "from her bedroom in Hanoi": "Started a company in Hanoi",
}


def _checks(pages: list[Layout]) -> list[str]:
    return [
        check_evidence(name, quote, read_page(url, html + FOOTER))
        for _, name, url, html, quotes in pages
        for quote in quotes
    ]


def test_true_facts_are_mostly_confirmed_and_never_lost() -> None:
    checks = _checks(TRUE)
    assert set(checks) <= {"checked", "page"}
    assert checks.count("checked") >= MIN_TRUE_CHECKED


def test_facts_about_someone_else_are_rarely_confirmed() -> None:
    assert _checks(FALSE).count("checked") <= MAX_FALSE_CHECKED


def test_words_that_do_not_prove_the_trait_need_the_second_check() -> None:
    """The rules see that the words are there, not what they mean. Lower this when they improve."""
    pages: list[Layout] = [(n, who, PAGE_URL, html, [quote]) for n, who, _, html, quote in HARD]
    assert _checks(pages).count("checked") == MAX_HARD_CHECKED
