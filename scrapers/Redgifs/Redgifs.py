"""
Scraper for redgifs.com

Based on the Redgifs scraper of https://github.com/stashapp/CommunityScrapers
(commit 93de743, by its contributors), under the GNU AGPL v3: see LICENSE.

Added here: performers by URL and by account name, pictures to choose from,
one request at a time, a pause after a refusal, and one message per kind of failure.

Other tools read this in the log of Stash, so keep it as it is:
"Failed to fetch <url>: <status>" and "HTTPError: <status>"
"""

import json
import os
import re
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import quote, urlsplit

from py_common import log
from py_common.cache import cache_to_disk
from py_common.config import get_config
from py_common.deps import ensure_requirements
from py_common.types import (
    PerformerSearchResult,
    ScrapedImage,
    ScrapedPerformer,
    ScrapedScene,
)
from py_common.util import scraper_args

ensure_requirements("requests")

import requests

import links

config = get_config(
    default="""
# Disambiguation of a performer made from an account. Left out when a performer of
# Stash with the link of this account is already on a stash-box, or has another one
disambiguation = RedGifs

# Optional: address of a Face Gallery server, such as http://192.168.1.2:5000
# The faces it found in your own videos of the account are then offered as pictures
face_gallery =

# How many of these faces at most
face_images = 5
"""
)

HERE = Path(__file__).absolute().parent
REFUSED = HERE / "refused.json"
PACE = 2  # seconds between two requests
PAUSE = 36 * 3600  # seconds without any request after a refusal
TIMEOUT = 15

session = requests.Session()


def fail(message: str) -> NoReturn:
    "Stash shows an error, and its log says which"
    log.error(message)
    print("null")  # else Stash complains about the missing answer instead
    sys.exit(69)


def refusal() -> dict[str, Any] | None:
    "The last refusal, as long as it counts"
    try:
        last = json.loads(REFUSED.read_text(encoding="utf-8"))
        return last if last["until"] > time.time() else None
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": 403, "until": time.time() + PAUSE}


def stop_if_refused(url: str) -> None:
    if last := refusal():
        until = datetime.fromtimestamp(last["until"]).strftime("%Y-%m-%d %H:%M")
        log.error(f"Failed to fetch {url}: {last['status']} (not asked again)")
        fail(
            f"REFUSED: RedGIFs refused an earlier request, nothing is asked before {until}. "
            f"To ask sooner, delete {REFUSED}"
        )


def get(url: str, headers: dict[str, str]) -> requests.Response:
    """
    One request at a time, even when Stash runs this script several times at once.
    The first refusal stops all of them: it is never retried nor worked around
    """
    with (HERE / "request.lock").open("a") as lock:
        try:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:  # Windows
            pass
        stop_if_refused(url)
        try:
            response = session.get(url, headers=headers, timeout=TIMEOUT)
        except requests.RequestException as error:
            fail(f"NO ANSWER from RedGIFs: {type(error).__name__}")
        status = response.status_code
        if 400 <= status < 500 and status not in (404, 408, 410):
            wait = response.headers.get("Retry-After", "")
            until = time.time() + max(PAUSE, int(wait) if wait.isdigit() else 0)
            REFUSED.write_text(
                json.dumps({"status": status, "until": until}), encoding="utf-8"
            )
        time.sleep(PACE)
    return response


@cache
def address() -> str:
    """
    A token only works from the address it was given to, and that of a proxy or a VPN
    can change at any time. Empty without a proxy: the address stays the same then
    """
    if not (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")):
        return ""
    try:
        response = session.get(
            "https://www.cloudflare.com/cdn-cgi/trace", timeout=TIMEOUT
        )
        return dict(x.split("=", 1) for x in response.text.splitlines())["ip"]
    except (requests.RequestException, ValueError, KeyError) as error:
        fail(f"NO ANSWER through the proxy: {type(error).__name__}")


# Temporary tokens expire exactly 24 hours after they're issued.
# The address is there for the cache: another one asks for another token
@cache_to_disk(ttl=23 * 60 * 60)
def auth_token(address: str) -> str:
    response = get("https://api.redgifs.com/v2/auth/temporary", {})
    if response.status_code != 200:
        # Not about one video or account: the status is the only thing to tell
        fail(f"HTTPError: {response.status_code} RedGIFs gave no temporary token")
    return response.json()["token"]


def fetch(api_url: str) -> dict[str, Any] | None:
    "None when it does not exist (any more). Every other failure ends the script"
    # Before the token: a refusal must name what was asked
    stop_if_refused(api_url)
    response = get(api_url, {"Authorization": "Bearer " + auth_token(address())})
    status = response.status_code
    if status == 200:
        return response.json()
    log.error(f"Failed to fetch {api_url}: {status} {response.reason}")
    if status in (404, 410):
        return None
    if 400 <= status < 500 and status != 408:
        fail("REFUSED: RedGIFs does not want to answer, this is not a deleted page")
    fail("NO ANSWER: a fault of RedGIFs, try again later")


def fetch_data(gif_id: str) -> dict[str, Any] | None:
    # The RedGIFs API only works with lowercased IDs, though other IDs are case-insensitive
    data = fetch(f"https://api.redgifs.com/v2/gifs/{gif_id.lower()}?users=yes")
    if data is None:
        log.warning(f"DELETED: RedGIFs has no '{gif_id}' (any more)")
    elif not data.get("user"):
        log.warning(f"NO ACCOUNT: '{gif_id}' exists, but RedGIFs names nobody")
    return data


# Stash asks twice for one performer found by name
@cache_to_disk(ttl=10 * 60)
def fetch_user(username: str) -> dict[str, Any]:
    name = quote(username, safe="")
    # The only answer with the full links of the account
    data = fetch(f"https://api.redgifs.com/v2/users/{name}/search?order=new&count=1")
    if data is None:
        return {}
    for user in data.get("users") or []:
        if (user.get("username") or "").lower() == username.lower():
            return user
    # An account that shows nothing is not in that answer
    return fetch(f"https://api.redgifs.com/v1/users/{name}") or {}


def to_date(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).date().isoformat()


def account_url(username: str) -> str:
    return f"https://www.redgifs.com/users/{username}"


def official_links(user: dict[str, Any]) -> list[str]:
    "The links the account gives, without those that go through RedGIFs"
    given = [user.get("profileUrl")]
    given += [url for key, url in user.items() if key.startswith("socialUrl")]
    good: dict[str, str] = {}
    for link in given:
        if not isinstance(link, str) or not (link := link.strip()):
            continue
        if "://" not in link:
            link = f"https://{link}"
        parts = urlsplit(link)
        host = (parts.hostname or "").removeprefix("www.")
        if parts.scheme not in ("http", "https") or "." not in host:
            continue
        if host == "redgifs.com" or host.endswith(".redgifs.com"):
            continue
        if page := links.read(link):
            # One way to write it, without what follows the name (a campaign, a tab)
            good.setdefault(page.key, page.url)
            continue
        good.setdefault(f"{host}{parts.path.rstrip('/')}?{parts.query}".lower(), link)
    return list(good.values())


def to_performers(user: dict[str, Any]) -> list[ScrapedPerformer]:
    performers: list[ScrapedPerformer] = []
    username = user.get("username")
    account = [account_url(username)] if username else []
    if name := user.get("name"):
        performers.append({"name": name, "urls": account + official_links(user)})
    if username and username != name:
        performers.append({"name": username, "urls": account})
    return performers


def simplified(name: str) -> str:
    return "".join(c for c in name.casefold() if c.isalnum())


def nicknames(user: dict[str, Any]) -> list[str]:
    """
    The name shown on the account and the nicknames in its links, each once.
    Never a legal name: nothing comes from the biography, and a shown name of
    several words is left out, as it could be one
    """
    shown = (user.get("name") or "").strip()
    names = [shown] if re.fullmatch(r"[^\s,]+", shown) else []
    for link in official_links(user):
        # Links to X, Reddit, Instagram... stay links only
        if (page := links.read(link)) and page.creator:
            names.append(page.name)
    good = {simplified(user["username"]): ""}
    for name in names:
        key = simplified(name)
        # "u480204273" is the number OnlyFans gives to who chose no nickname
        if len(key) > 2 and not re.fullmatch(r"u?\d+", key):
            good.setdefault(key, name)
    return [name for name in good.values() if name]


def biography_links(user: dict[str, Any]) -> list[str]:
    """
    The links in the biography that are not among the official ones, only those under
    a name of the account: the others can be of a partner or a friend
    """
    official = official_links(user)
    known = {page.key for link in official if (page := links.read(link))}
    names = [user["username"], *nicknames(user)]
    names += [page.name for link in official if (page := links.read(link))]
    mine = {key for name in names if len(key := simplified(name)) > 2}
    good: list[str] = []
    for page in links.written_in(user.get("description") or ""):
        if page.key in known:
            continue
        name = simplified(page.name)
        if name in mine or any(len(key) > 4 and key in name for key in mine):
            good.append(page.url)
        else:
            log.info(f"In the biography, perhaps of somebody else: {page.url}")
    return good


def disambiguation(username: str) -> str:
    "Empty when Stash already knows this account under a better identity"
    text = str(config.disambiguation or "").strip()
    if not text:
        return ""
    try:
        from py_common.graphql import callGraphQL
        from py_common.graphql import config as stash

        if not stash.api_key:  # Stash would refuse, and log an error each time
            return text
        found = callGraphQL(
            """query($url: String!) {
                findPerformers(
                    filter: {per_page: -1}
                    performer_filter: {url: {value: $url, modifier: INCLUDES}}
                ) { performers { disambiguation urls stash_ids { stash_id } } }
            }""",
            {"url": f"redgifs.com/users/{username}"},
        )
        for performer in (found or {})["findPerformers"]["performers"]:
            mine = any(
                (extract_username(url) or "").lower() == username.lower()
                for url in performer["urls"]
            )
            if mine and (performer["stash_ids"] or performer["disambiguation"]):
                return ""
    except (Exception, SystemExit) as error:  # Stash asked for a key, or is elsewhere
        log.debug(f"Performers of Stash not read: {type(error).__name__}")
    return text


def pictures(username: str, profile: str | None) -> list[str]:
    """
    The picture of the profile and the faces of Face Gallery. Stash keeps the first
    one for a new performer, and lets you choose for one that exists
    """
    own = [profile] if profile else []
    address = str(config.face_gallery or "").strip().rstrip("/")
    if not address:
        return own
    try:
        from faces import find_faces

        people, sure = find_faces(address, username, int(config.face_images))
    except Exception as error:  # the scraper works without it
        log.warning(f"No face from Face Gallery: {type(error).__name__}: {error}")
        return own
    if not people:
        log.info("Face Gallery has no face for this account")
        return own
    if not sure:
        log.warning("Too few faces to say who is who: check the picture")
        return own + people[0]
    if len(people) == 1:
        # An account can post others: a face of its videos says more than its picture
        log.info(f"Pictures: {len(people[0])} face(s) of your videos, the profile's own is second")
        return people[0][:1] + own + people[0][1:]
    log.warning(
        f"{len(people)} different people on the videos of this account: "
        "choose the picture yourself"
    )
    turns = max(len(faces) for faces in people)
    return own + [faces[i] for i in range(turns) for faces in people if i < len(faces)]


def to_scraped_performer(user: dict[str, Any]) -> ScrapedPerformer:
    username = user["username"]
    performer: ScrapedPerformer = {
        "name": username,
        "urls": [account_url(username), *official_links(user), *biography_links(user)],
    }
    if text := disambiguation(username):
        performer["disambiguation"] = text
    if aliases := nicknames(user):
        performer["aliases"] = ", ".join(aliases)
    if details := (user.get("description") or "").strip():
        performer["details"] = details
    # RedGIFs gives no gender today
    gender = str(user.get("gender") or "").upper()
    if gender in ("MALE", "FEMALE", "TRANSGENDER_MALE", "TRANSGENDER_FEMALE"):
        performer["gender"] = gender
    if images := pictures(username, user.get("profileImageUrl")):
        performer["images"] = images
    return performer


def to_scraped_scene(data: dict[str, Any]) -> ScrapedScene:
    gif = data["gif"]
    user = data.get("user") or {}

    scene: ScrapedScene = {
        "date": to_date(gif["createDate"]),
        "urls": [f"https://www.redgifs.com/watch/{gif['id']}"],
    }
    if title := gif.get("title"):
        scene["title"] = title
    if details := gif.get("description"):
        scene["details"] = details
    if tags := gif.get("tags"):
        scene["tags"] = [{"name": t} for t in tags]
    if duration := gif.get("duration"):
        scene["duration"] = round(duration)
    if poster := gif["urls"].get("poster"):
        scene["image"] = poster
    if name := user.get("name"):
        scene["studio"] = {"name": name, "urls": [user["url"]] if user.get("url") else []}
    if performers := to_performers(user):
        scene["performers"] = performers

    return scene


def to_scraped_image(data: dict[str, Any]) -> ScrapedImage:
    gif = data["gif"]
    user = data.get("user") or {}

    image: ScrapedImage = {
        "date": to_date(gif["createDate"]),
        "urls": [f"https://www.redgifs.com/watch/{gif['id']}"],
    }
    if title := gif.get("title"):
        image["title"] = title
    if details := gif.get("description"):
        image["details"] = details
    if tags := gif.get("tags"):
        image["tags"] = [{"name": t} for t in tags]
    if name := user.get("name"):
        image["studio"] = {"name": name, "urls": [user["url"]] if user.get("url") else []}
    if performers := to_performers(user):
        image["performers"] = performers

    return image


def extract_id(string: str) -> str | None:
    # Redgifs URLs are in the format https://www.redgifs.com/watch/identifier
    if match := re.search(r"redgifs.com/watch/(\w+)", string):
        return match.group(1)

    # Filenames are either 'Redgifs_identifier' or 'Title of Clip [identifier]'
    filename = Path(string).name
    if (match := re.search(r"Redgifs_(\w+)", filename)) or (
        match := re.search(r"\[(\w+)\]", filename)
    ):
        return match.group(1)

    return None


def extract_username(string: str) -> str | None:
    if match := re.search(r"redgifs\.com/users/([\w.-]+)", string, re.I):
        return match[1]
    return None


def fragment_ids(fragment: dict[str, Any]) -> Iterator[str]:
    "Candidate IDs from a fragment, most reliable first"
    # Other sites' URLs (IAFD, StashDB, ...) can share the list
    for url in fragment.get("urls") or []:
        if identifier := extract_id(url):
            yield identifier
    names = [Path(f["path"]).stem for f in fragment.get("files") or [] if f.get("path")]
    if title := fragment.get("title"):
        names.append(title)
    for name in names:
        if identifier := extract_id(name):
            yield identifier
    # IDs are three words run together, so usually the longest word in any other name:
    # 'ColorfulCapitalGermanspaniel-silent', 'redgifs_identifier', '001_Identifier-mobile'
    for name in names:
        words = dict.fromkeys(re.findall(r"[A-Za-z]+", name))
        yield from sorted(words, key=len, reverse=True)[:3]


def data_from_fragment(fragment: dict[str, Any]) -> dict[str, Any] | None:
    for identifier in dict.fromkeys(i.lower() for i in fragment_ids(fragment)):
        if data := fetch_data(identifier):
            return data
    log.error("Could not find a Redgifs ID in the fragment's URLs, files or title")
    return None


def scene_by_url(url: str) -> ScrapedScene | None:
    if not (identifier := extract_id(url)):
        log.error(f"Could not extract ID from URL: {url}")
        return None
    if not (data := fetch_data(identifier)):
        return None
    return to_scraped_scene(data)


def scene_by_name(name: str) -> list[ScrapedScene]:
    "Searching only works by ID or URL"
    identifier = extract_id(name) or name.strip()
    if not (data := fetch_data(identifier)):
        return []
    return [to_scraped_scene(data)]


def scene_by_fragment(fragment: dict[str, Any]) -> ScrapedScene | None:
    if not (data := data_from_fragment(fragment)):
        return None
    return to_scraped_scene(data)


def image_by_url(url: str) -> ScrapedImage | None:
    if not (identifier := extract_id(url)):
        log.error(f"Could not extract ID from URL: {url}")
        return None
    if not (data := fetch_data(identifier)):
        log.error(f"Could not fetch data for '{identifier}', removed from site?")
        return None
    return to_scraped_image(data)


def image_by_fragment(fragment: dict[str, Any]) -> ScrapedImage | None:
    if not (data := data_from_fragment(fragment)):
        return None
    return to_scraped_image(data)


def user_or_fail(username: str) -> dict[str, Any]:
    user = fetch_user(username.lower())
    if not user.get("username"):
        fail(f"DELETED: RedGIFs has no account '{username}' (any more)")
    if (status := user.get("status")) and status != "active":
        log.warning(f"The account '{username}' is marked '{status}'")
    return user


def performer_by_url(url: str) -> ScrapedPerformer | None:
    if not (username := extract_username(url)):
        log.error(f"No account in this URL: {url}")
        return None
    return to_scraped_performer(user_or_fail(username))


def performer_by_name(name: str) -> list[PerformerSearchResult]:
    """
    Only the exact name of an account, its URL, or the name of a file that carries it
    ("... Porn Gif by account RedGIFs"): one request
    """
    username = (
        extract_username(name)
        or links.account_in_title(name)
        or name.strip().lstrip("@")
    )
    if not re.fullmatch(r"[\w.-]+", username):
        log.error("The name of a RedGIFs account has no space")
        return []
    user = fetch_user(username.lower())
    if not user.get("username"):
        log.warning(f"DELETED: RedGIFs has no account '{username}' (any more)")
        return []
    return [{"name": user["username"], "urls": [account_url(user["username"])]}]


def performer_by_fragment(fragment: dict[str, Any]) -> ScrapedPerformer | None:
    for url in [*(fragment.get("urls") or []), fragment.get("url") or ""]:
        if extract_username(url):
            return performer_by_url(url)
    log.error("This performer has no link to a RedGIFs account")
    return None


if __name__ == "__main__":
    op, args = scraper_args()
    result = None
    match op, args:
        case "scene-by-url", {"url": url} if url:
            result = scene_by_url(url)
        case "scene-by-name", {"name": name} if name:
            result = scene_by_name(name)
        case "scene-by-fragment" | "scene-by-query-fragment", fragment:
            result = scene_by_fragment(fragment)
        case "image-by-url", {"url": url} if url:
            result = image_by_url(url)
        case "image-by-fragment", fragment:
            result = image_by_fragment(fragment)
        case "performer-by-url", {"url": url} if url:
            result = performer_by_url(url)
        case "performer-by-name", {"name": name} if name:
            result = performer_by_name(name)
        case "performer-by-fragment", fragment:
            result = performer_by_fragment(fragment)
        case _:
            log.error(f"Operation: {op}, arguments: {json.dumps(args)}")
            sys.exit(1)

    print(json.dumps(result))
