"""
Scraper for jacquieetmichelelite.com

The site has no usable search: movies and performers are found by comparing the
name with the addresses of its sitemap, which is cached next to this file.
"""

import difflib
import html
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import requests
from py_common import log
from py_common.types import ScrapedGroup, ScrapedPerformer, ScrapedScene
from py_common.util import scraper_args

BASE = "https://www.jacquieetmichelelite.com"
SITEMAP = f"{BASE}/fr/sitemap/sitemap.xml"
CACHE = Path(__file__).absolute().with_name("sitemap-cache.json")
CACHE_TTL = 7 * 24 * 3600
MAX_RESULTS = 6
DELAY = 0.5  # seconds between two requests

SITE = r"^https?://(?:www\.)?jacquieetmichelelite\.com/(?:fr|en)/porn-movie/"
MOVIE_URL = re.compile(
    SITE + r"(?!pornstar/)[^/?#]+/(\d+)/([^/?#]+?)(?:\.html)?(?:[?#].*)?$", re.IGNORECASE
)
PERFORMER_URL = re.compile(
    SITE + r"pornstar/(\d+)/([^/?#]+?)(?:\.html)?(?:[?#].*)?$", re.IGNORECASE
)

session = requests.Session()
session.headers["User-Agent"] = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
)
next_request = 0.0


def fetch(url: str) -> str:
    """The page at this address, or an empty string when it cannot be read"""
    global next_request
    for attempt in range(2):
        time.sleep(max(0.0, next_request - time.monotonic()))
        try:
            response = session.get(url, timeout=(5, 15))
            response.raise_for_status()
            response.encoding = "utf-8"
            return response.text
        except requests.RequestException as error:
            log.warning(f"Attempt {attempt + 1} failed for {url}: {error}")
        finally:
            next_request = time.monotonic() + DELAY
    log.error(f"Could not read {url}")
    return ""


def text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def paragraphs(fragment: str) -> str:
    raw = re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", fragment))
    # Some biographies are escaped twice
    raw = html.unescape(html.unescape(raw)).replace("\xa0", " ")
    return "\n".join(filter(None, (line.strip() for line in raw.splitlines())))


def compact(data: dict) -> dict:
    return {k: v for k, v in data.items() if v}


# Search


def words(name: str) -> str:
    """File name, title or address as plain lowercase words"""
    if re.search(r"\.\w{2,4}$", name):
        name = os.path.basename(name.replace("\\", "/"))
    name = re.sub(
        r"\.(mp4|mkv|avi|wmv|mov|m4v|ts|webm|mpe?g)$", "", name.strip(), flags=re.IGNORECASE
    )
    name = name.lower().replace("œ", "oe").replace("æ", "ae")
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"['`]", "", name)
    name = re.sub(r"[^a-z0-9]+", " ", name).strip()
    name = re.sub(r"^\d{3,4}p | \d{3,4}p$", "", name)
    return re.sub(r"\bvol(?:ume)? ?(?=\d)", "", name)


def squash(name: str) -> str:
    return words(name).replace(" ", "")


def catalogue() -> list[str]:
    """Addresses of every movie and performer"""
    cached: dict = {}
    try:
        cached = json.loads(CACHE.read_text(encoding="utf-8"))
        # "performers" is missing from caches written by older versions
        if cached.get("performers") and time.time() - cached["time"] < CACHE_TTL:
            return cached["urls"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass

    log.info("Reading the site's catalogue, this takes a few seconds")

    def locations(page: str) -> list[str]:
        return [html.unescape(u) for u in re.findall(r"<loc>\s*([^<\s]+)", page)]

    parts = [u for u in locations(fetch(SITEMAP)) if ".xml" in u and u.startswith(f"{BASE}/")]
    pages = [fetch(part) for part in parts]
    urls = sorted(
        {u for p in pages for u in locations(p) if MOVIE_URL.match(u) or PERFORMER_URL.match(u)}
    )
    # An incomplete catalogue must never replace a complete one
    if not urls or not all(pages):
        log.warning("The catalogue is incomplete, it will be read again next time")
        return cached.get("urls") or urls if isinstance(cached, dict) else urls
    try:
        temporary = CACHE.with_name(f"{CACHE.name}.{os.getpid()}")
        temporary.write_text(
            json.dumps({"time": time.time(), "performers": True, "urls": urls}), encoding="utf-8"
        )
        temporary.replace(CACHE)
    except OSError as error:
        log.warning(f"Could not save the catalogue: {error}")
    return urls


def exact_matches(name: str, pattern: re.Pattern) -> list[str]:
    wanted = squash(name)
    if not wanted:
        return []
    found = [(u, pattern.match(u)) for u in catalogue()]
    return [u for u, match in found if match and squash(match[2]) == wanted]


def search(name: str, pattern: re.Pattern) -> list[str]:
    """Closest addresses, best first"""
    query = words(name)
    if not query:
        return []
    wanted = set(query.split())
    scored = []
    for url in catalogue():
        if not (match := pattern.match(url)):
            continue
        title = words(match[2])
        if title.replace(" ", "") == query.replace(" ", ""):
            score = 2.0
        else:
            common = len(wanted & set(title.split())) / len(wanted)
            score = 0.5 * common + 0.5 * difflib.SequenceMatcher(None, query, title).ratio()
        if score >= 0.55:
            scored.append((score, url))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [url for _, url in scored[:MAX_RESULTS]]


# Performers


def performer_from_url(url: str) -> ScrapedPerformer | None:
    if not PERFORMER_URL.match(url or "") or not (page := fetch(url)):
        return None
    name = re.search(r"<h1[^>]*actor-details__title[^>]*>(.*?)</h1>", page, re.DOTALL)
    if not name:
        log.error(f"No performer found at {url}, the site may have changed")
        return None
    image = re.search(r'class="actor-details__img"\s+src="([^"]+)"', page)
    details = re.search(
        r"actor-details__description__title[^>]*>.*?</h2>(.*?)</div>", page, re.DOTALL
    )
    biography = paragraphs(details[1]) if details else ""
    if "en cours de rédaction" in biography:  # placeholder
        biography = ""
    return compact(
        {
            "name": text(name[1]),
            "urls": [url],
            "images": [html.unescape(image[1])] if image else None,
            "details": biography,
        }
    )


def performer_from_fragment(args: dict) -> ScrapedPerformer | None:
    if url := known_url(args, PERFORMER_URL):
        return performer_from_url(url)
    found = exact_matches(args.get("name") or "", PERFORMER_URL)
    if len(found) != 1:
        log.info(f"{len(found)} performers found for '{args.get('name')}'")
        return None
    return performer_from_url(found[0])


def performers_by_name(name: str) -> list[ScrapedPerformer]:
    # Stash asks for the full page of the one that is picked
    return [
        {"name": PERFORMER_URL.match(url)[2].replace("-", " ").title(), "urls": [url]}
        for url in search(name, PERFORMER_URL)
    ]


# Movies


def json_ld_video(page: str) -> dict:
    for block in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", page, re.DOTALL):
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for node in nodes:
            if isinstance(node, dict) and node.get("@type") in ("VideoObject", "Movie"):
                return node
    return {}


def cast(page: str, video: dict) -> list[ScrapedPerformer]:
    # The page only shows the main roles, the JSON-LD has the full cast
    people = [
        (p.get("name"), p.get("url")) for p in video.get("actor") or [] if isinstance(p, dict)
    ]
    images = {}
    shown = []
    for attributes, block in re.findall(
        r"<a\s([^>]*\bactor-item--main\b[^>]*)>(.*?)</a>", page, re.DOTALL
    ):
        link = re.search(r'href="(/[^"]+)"', attributes)
        name = re.search(r"actor-item__title[^>]*>(.*?)</div>", block, re.DOTALL)
        image = re.search(r'<img[^>]*\ssrc="([^"]+)"', block)
        if name:
            shown.append((name[1], BASE + link[1] if link else None))
            if image:
                images[text(name[1])] = html.unescape(image[1])
    performers = {}
    for name, link in people or shown:
        name = text(name or "")
        if name and name not in performers:
            performers[name] = compact(
                {
                    "name": name,
                    "urls": [link] if link else None,
                    "images": [images[name]] if name in images else None,
                }
            )
    return list(performers.values())


def movie_from_url(url: str | None) -> dict | None:
    """What scenes and groups have in common"""
    if not url or not (match := MOVIE_URL.match(url)) or not (page := fetch(url)):
        return None
    heading = re.search(r"<h1[^>]*content-detail__title[^>]*>(.*?)</h1>", page, re.DOTALL)
    if not heading:
        log.error(f"No movie found at {url}, the site may have changed")
        return None
    video = json_ld_video(page)
    movie: dict = {"title": text(heading[1]), "url": url, "code": match[1]}

    for item in re.findall(r'<li class="content-detail__info">(.*?)</li>', page, re.DOTALL):
        label, _, value = (part.strip() for part in text(item).partition(":"))
        match label.lower():
            case "durée" | "duration":
                minutes = re.match(r"\d+", value)
                movie["duration"] = f"{minutes[0]}:00" if minutes else None
            case "studio":
                movie["studio"] = {"name": value} if value else None
            case "réalisateur" | "director":
                movie["director"] = value

    if date := re.match(r"\d{4}-\d\d-\d\d", str(video.get("datePublished") or "")):
        movie["date"] = date[0]
    if details := re.search(
        r'<div class="content-detail__description">(.*?)</div>', page, re.DOTALL
    ):
        movie["details"] = paragraphs(details[1])
    movie["performers"] = cast(page, video)

    # The links under the movie mix performers (?actors=) and tags (?tags=)
    tags = re.findall(
        r'<a\s[^>]*href="[^"]*[?&](?:amp;)?tags=[^"]*"[^>]*content-detail__seo-tag[^>]*>(.*?)</a>',
        page,
        re.DOTALL,
    )
    movie["tags"] = [{"name": name} for name in dict.fromkeys(map(text, tags)) if name]

    if image := re.search(r'property="og:image"\s+content="([^"]+)"', page):
        movie["image"] = html.unescape(image[1])
    if cover := re.search(r'data-movie-cover[^>]*>\s*<img[^>]*\ssrc="([^"]+)"', page):
        movie["cover"] = html.unescape(cover[1])
    return movie


def to_group(movie: dict) -> ScrapedGroup:
    return compact(
        {
            "name": movie["title"],
            "urls": [movie["url"]],
            "date": movie.get("date"),
            "duration": movie.get("duration"),
            "director": movie.get("director"),
            "synopsis": movie.get("details"),
            "studio": movie.get("studio"),
            "front_image": movie.get("cover"),
        }
    )


def to_scene(movie: dict, full: bool = True) -> ScrapedScene:
    performers = movie["performers"]
    if full:
        # Their own pages have the picture and the biography used to create them
        performers = [
            {**p, **(performer_from_url(p["urls"][0]) or {}), "name": p["name"]}
            if p.get("urls")
            else p
            for p in performers
        ]
    return compact(
        {
            "title": movie["title"],
            "code": movie["code"],
            "urls": [movie["url"]],
            "date": movie.get("date"),
            "details": movie.get("details"),
            "director": movie.get("director"),
            "studio": movie.get("studio"),
            "performers": performers,
            "tags": movie["tags"],
            "groups": [to_group(movie)],
            "image": movie.get("image") or movie.get("cover"),
        }
    )


def known_url(args: dict, pattern: re.Pattern) -> str | None:
    urls = [args.get("url"), *(args.get("urls") or [])]
    return next((u for u in urls if u and pattern.match(u)), None)


def scene_from_url(url: str | None) -> ScrapedScene | None:
    movie = movie_from_url(url)
    return to_scene(movie) if movie else None


def scene_from_fragment(args: dict) -> ScrapedScene | None:
    """Only an exact name counts: no result is better than the wrong movie"""
    if url := known_url(args, MOVIE_URL):
        return scene_from_url(url)
    # Without a title Stash sends the file name as the title
    names = [args.get("title")]
    names += [f.get("path") for f in args.get("files") or [] if isinstance(f, dict)]
    for name in filter(None, names):
        found = exact_matches(name, MOVIE_URL)
        if len(found) > 1:
            log.warning(f"Several movies are named '{name}', search by name instead")
            return None
        if found:
            return scene_from_url(found[0])
    log.info(f"No movie found for '{args.get('title')}'")
    return None


def scenes_by_name(name: str) -> list[ScrapedScene]:
    movies = [movie_from_url(url) for url in search(name, MOVIE_URL)]
    return [to_scene(movie, full=False) for movie in movies if movie]


if __name__ == "__main__":
    op, args = scraper_args()
    result = None
    match op, args:
        case "performer-by-name", {"name": name} if name:
            result = performers_by_name(name)
        case "performer-by-fragment", _:
            result = performer_from_fragment(args)
        case "performer-by-url", {"url": url} if url:
            result = performer_from_url(url)
        case "scene-by-name", {"name": name} if name:
            result = scenes_by_name(name)
        case "scene-by-url", {"url": url} if url:
            result = scene_from_url(url)
        case "scene-by-fragment" | "scene-by-query-fragment", _:
            result = scene_from_fragment(args)
        case "group-by-url", {"url": url} if url:
            movie = movie_from_url(url)
            result = to_group(movie) if movie else None
        case _:
            log.error(f"Not implemented: Operation: {op}, arguments: {json.dumps(args)}")
            sys.exit(1)
    print(json.dumps(result))
