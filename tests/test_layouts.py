"""Ordinary page layouts, scored together, so the rules drift neither too strict nor too loose.

Every person and company is invented. TRUE holds facts about the person. FALSE holds facts about
someone else on the same page, all of them hard. Change a limit only together with the rules.
"""

from __future__ import annotations

from core.evidence import check_evidence
from core.links import read_page

MIN_TRUE_CHECKED = 38  # of 53
MAX_FALSE_CHECKED = 3  # of 14

FOOTER = (
    "<footer><p>Copyright 2026. All rights reserved. We use cookies to make this "
    "website work better for everyone who visits it, and you can change this at any "
    "time in the settings below.</p></footer>"
)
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
