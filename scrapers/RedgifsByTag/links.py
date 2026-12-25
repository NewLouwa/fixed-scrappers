"""
What a link says of an account: its site, its name there, and one way to write it.
Text only: nothing here asks any site anything
"""

import re
from typing import NamedTuple
from urllib.parse import urlsplit

# Where creators sell under the name they work under: that name is an alias.
# On any other site, anybody can be called so
CREATORS = (
    "onlyfans.com",
    "fansly.com",
    "mym.fans",
    "fanvue.com",
    "loyalfans.com",
    "fancentro.com",
    "justfor.fans",
    "manyvids.com",
    "chaturbate.com",
    "stripchat.com",
    "camsoda.com",
    "bongacams.com",
    "cam4.com",
    "profiles.myfreecams.com",
)
# Sites where the name comes first in the address
FIRST = (
    *CREATORS,
    "x.com",
    "instagram.com",
    "tiktok.com",
    "patreon.com",
    "beacons.ai",
    "linktr.ee",
    "allmylinks.com",
    "throne.com",
)
# And the others
PATHS = {
    "manyvids.com": r"/profile/\d+/([\w-]+)",
    "bongacams.com": r"/(?:profile/)?([\w-]+)",
    "reddit.com": r"/(?:user|u)/([\w-]+)",
    "pornhub.com": r"/(?:model|pornstar|users)/([\w-]+)",
    "xvideos.com": r"/(?:profiles|models|pornstars|channels)/([\w-]+)",
    "xhamster.com": r"/(?:creators|pornstars|users)/([\w-]+)",
    "clips4sale.com": r"/studio/\d+/([\w-]+)",
}
# Pages of these sites that are nobody's
NOT_A_NAME = re.compile(
    r"home|explore|search|intent|share|hashtag|settings|login|signup|signin|register"
    r"|privacy|terms|tos|about|help|contact|reels?|stories|jobs|notifications|messages"
    r"|legal|blog|pricing|tags?|discover|in|en|fr|girls|female|male|trans|couples"
    r"|models?|auth|accounts|apps?|profile|action|posts?|media|my|\d+",
    re.I,
)


class Page(NamedTuple):
    url: str
    name: str
    creator: bool

    @property
    def key(self) -> str:
        "The same for every way to write this page"
        return self.url.lower().replace("://www.", "://")


def read(link: str) -> Page | None:
    "None when it is not the page of an account on a site known here"
    try:
        parts = urlsplit(link if "://" in link else f"https://{link}")
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    host = re.sub(r"^(?:www|m|mobile|old|new|fr|en)\.", "", host)
    if host == "twitter.com":
        host = "x.com"
    if host not in FIRST and host not in PATHS:
        return None
    match = re.match(
        PATHS.get(host, r"/@?([\w.-]{2,60})") + r"(?=/|$)", parts.path, re.I
    )
    if not match or NOT_A_NAME.fullmatch(match[1]):
        return None
    path = match[0]
    if host in FIRST and host != "manyvids.com":
        path = f"/@{match[1]}" if host == "tiktok.com" else f"/{match[1]}"
    www = "www." if (parts.hostname or "").lower().startswith("www.") else ""
    return Page(f"https://{www}{host}{path}", match[1], host in CREATORS)


LINK = re.compile(r"(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}/[^\s<>\"'|,;)]*", re.I)
# "OF: name", "IG @name": a name said without its link
SAID = re.compile(
    r"(?<![\w./@])(onlyfans|of|fansly|mym|instagram|insta|ig|twitter|x|tiktok)"
    r"\s*(?::\s*@?|=\s*@?|@)\s*([\w.-]{3,30})(?![\w./-])",
    re.I,
)
SITES = {
    "onlyfans": "onlyfans.com",
    "of": "onlyfans.com",
    "fansly": "fansly.com",
    "mym": "mym.fans",
    "instagram": "instagram.com",
    "insta": "instagram.com",
    "ig": "instagram.com",
    "twitter": "x.com",
    "x": "x.com",
    "tiktok": "tiktok.com",
}


def written_in(text: str) -> list[Page]:
    "The accounts a biography names, by a link or by the site and the name"
    links = [m[0].rstrip(".!?") for m in LINK.finditer(text)]
    links += [f"{SITES[m[1].lower()]}/{m[2].rstrip('.-')}" for m in SAID.finditer(text)]
    pages = [page for link in links if (page := read(link))]
    return list({page.key: page for page in reversed(pages)}.values())[::-1]


# The title of a page of RedGIFs, which downloaders use as the name of the file
TITLES = (
    re.compile(r"porn[\s_]+gifs?[\s_]+by[\s_]+(\S.*?)(?:___|[\s_]*[|｜][\s_]*|\s+)redgifs", re.I),
    re.compile(r"^(\S+?)[\s_]*[_'’]s[\s_]+porn[\s_]+gifs?[\s_]+collections?", re.I),
)


def account_in_title(text: str) -> str | None:
    for title in TITLES:
        if match := title.search(text.strip()):
            return re.sub(r"\s+", "_", match[1])
    return None
