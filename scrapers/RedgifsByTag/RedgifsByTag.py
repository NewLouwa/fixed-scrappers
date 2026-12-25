"""
Scraper for redgifs.com, for files without the ID of the video in their name:
"Amateur_Beach_Big_Hat_Porn_Gif_by_someone___RedGIFs.mp4"

The scraper Redgifs finds the files that have the ID. This one works alone, with Python
only: nothing to set, nothing else to install. One request at a time, and the first
refusal of the site stops it, together with the Redgifs scraper beside it if there is one.

Based on the Redgifs scraper of https://github.com/stashapp/CommunityScrapers
(by its contributors), under the GNU AGPL v3: see LICENSE
"""

import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NoReturn
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

import filenames
import links
import pictures

HERE = Path(__file__).absolute().parent
LISTS = HERE / "lists"
BESIDE = HERE.parent / "Redgifs"
SHARED = BESIDE if (BESIDE / "Redgifs.py").is_file() else HERE
REFUSED = SHARED / "refused.json"
LOCK = SHARED / "request.lock"
PACE = 4  # seconds between two requests
PAUSE = 36 * 3600  # seconds without any request after a refusal
TIMEOUT = 15
PER_PAGE = 100
FEW_PAGES = 3  # an account up to there is read whole
NO_TAG_PAGES = 10  # the same, for a name without tags
MOST_COVERS = 6  # looked at for one file
MOST_PAGES = 60  # of one account and its tags
MOST_RESULTS = 40  # of a search


def log(level: str, message: str) -> None:
    "The way Stash reads it: d, i, w or e"
    print(f"\x01{level}\x02{message}", file=sys.stderr, flush=True)


def fail(message: str) -> NoReturn:
    log("e", message)
    print("null")
    sys.exit(69)


def stop_if_refused() -> None:
    try:
        last = json.loads(REFUSED.read_text(encoding="utf-8"))
        status, until = last["status"], float(last["until"])
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError):
        status, until = 403, time.time() + PAUSE
    if until > time.time():
        when = datetime.fromtimestamp(until).strftime("%Y-%m-%d %H:%M")
        fail(
            f"REFUSED: RedGIFs refused an earlier request ({status}), nothing is asked "
            f"before {when}. To ask sooner, delete {REFUSED}"
        )


def get(
    url: str, headers: dict[str, str], read: Callable[[bytes], Any] = json.loads
) -> tuple[int, Any]:
    "One request at a time, even when Stash runs this script several times at once"
    with LOCK.open("a") as lock:
        try:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:  # Windows
            pass
        stop_if_refused()
        headers = {"User-Agent": "stash-scraper-redgifs-by-tag", **headers}
        try:
            with urlopen(Request(url, headers=headers), timeout=TIMEOUT) as response:
                status, answer = response.status, read(response.read())
        except HTTPError as error:
            status, answer = error.code, None
            if 400 <= status < 500 and status not in (404, 408, 410):
                wait = error.headers.get("Retry-After", "")
                until = time.time() + max(PAUSE, int(wait) if wait.isdigit() else 0)
                REFUSED.write_text(
                    json.dumps({"status": status, "until": until}), encoding="utf-8"
                )
        except (OSError, ValueError) as error:
            fail(f"NO ANSWER from RedGIFs: {type(error).__name__}")
        time.sleep(PACE)
    return status, answer


def fetch(url: str) -> dict[str, Any] | None:
    "None when it does not exist (any more). Every other failure ends the script"

    def token() -> str | None:
        status, answer = get("https://api.redgifs.com/v2/auth/temporary", {})
        if status != 200:
            fail(f"HTTPError: {status} RedGIFs gave no temporary token")
        return answer["token"]

    # A token only works from the address it was given to: with a proxy or a VPN, which
    # can change it at any time, one is asked for at each run
    global own_token
    if not own_token:
        moving = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        own_token = token() if moving else kept("token", 23 / 24, token)
    status, answer = get(url, {"Authorization": f"Bearer {own_token}"})
    if status == 200:
        return answer
    log("e", f"Failed to fetch {url}: {status}")
    if status in (404, 410):
        return None
    if 400 <= status < 500 and status != 408:
        fail("REFUSED: RedGIFs does not want to answer, this is not a deleted page")
    fail("NO ANSWER: a fault of RedGIFs, try again later")


own_token: str | None = None


def list_file(key: str) -> Path:
    return LISTS / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"


def keep(key: str, value: Any) -> None:
    LISTS.mkdir(exist_ok=True)
    for old in LISTS.glob("*.json"):
        if time.time() - old.stat().st_mtime > 31 * 86400:
            old.unlink(missing_ok=True)
    part = list_file(key).with_suffix(f".{os.getpid()}")
    part.write_text(json.dumps(value), encoding="utf-8")
    part.replace(list_file(key))


def kept(key: str, days: float, make: Callable[[], Any]) -> Any:
    "Answers of the site, so that the next files do not ask for them again"
    file = list_file(key)
    try:
        if time.time() - file.stat().st_mtime < days * 86400:
            return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if (value := make()) is not None:
        keep(key, value)
    return value


def known_tags() -> dict[str, int]:
    "Every tag of the site, and how many videos have it"

    def ask() -> dict[str, int] | None:
        data = fetch("https://api.redgifs.com/v1/tags")
        return data and {tag["name"]: tag["count"] for tag in data["tags"]}

    return kept("tags", 30, ask) or {}


def read_videos(username: str, tags: list[str], most: int) -> list[dict[str, Any]] | int | None:
    "The videos of an account with all these tags. Their pages when above most, None when gone"
    name = quote(username.lower(), safe="")
    url = f"https://api.redgifs.com/v2/users/{name}/search?order=new&count={PER_PAGE}"
    if tags:
        url += f"&tags={quote(','.join(sorted(tags)), safe=',')}"

    def ask() -> list[dict[str, Any]] | int | None:
        found: dict[str, dict[str, Any]] = {}
        page = pages = 1
        while page <= pages:
            if (data := fetch(f"{url}&page={page}")) is None:
                return None
            pages = data.get("pages") or 1
            if pages > most:
                return pages
            for gif in data.get("gifs") or []:
                found[gif["id"]] = {
                    "id": gif["id"],
                    "tags": gif.get("tags") or [],
                    "duration": gif.get("duration"),
                    "width": gif.get("width"),
                    "height": gif.get("height"),
                    "createDate": gif["createDate"],
                    "poster": (gif.get("urls") or {}).get("poster"),
                }
            page += 1
        return list(found.values())

    return kept(f"{url} {most}", 7, ask)


def videos_with_tags(username: str, tags: list[str]) -> list[dict[str, Any]] | None:
    """
    The videos of an account that have all these tags. A small account is read once and
    for all its files, a big one by tags. None when it is not possible
    """
    videos = read_videos(username, [], FEW_PAGES)
    if isinstance(videos, list):
        wanted = {tag.casefold() for tag in tags}
        return [
            gif for gif in videos if wanted <= {tag.casefold() for tag in gif["tags"]}
        ]
    if videos is None:
        return None
    videos = read_videos(username, tags, MOST_PAGES)
    if isinstance(videos, int):
        log("w", f"'{username}' has too many videos with these tags")
        return None
    return videos


def watch_url(gif: dict[str, Any]) -> str:
    return f"https://www.redgifs.com/watch/{gif['id']}"


def id_from_tags(name: filenames.Name, file: filenames.File | None) -> str | None:
    "Only when a single video fits: a wrong one is worse than none"
    tags = filenames.split_tags(name, known_tags())
    if not tags and name.tags:
        log("e", f"No RedGIFs tag in this name: {name.tags}")
        return None
    if file is None:
        log("e", "Stash gave no duration for this file: search by its name and choose")
        return None

    if not tags:
        return id_from_account(name.username, file)
    if (videos := videos_with_tags(name.username, tags)) is None:
        log("e", f"The videos of '{name.username}' cannot be read, account deleted?")
        return None
    alike = [
        gif
        for gif in videos
        if filenames.same_tags(name, gif["tags"]) and filenames.same_file(file, gif)
    ]
    # Accounts post a video again under another ID. That is still the video, but the one
    # that was there when the file was downloaded is better
    fit = [gif for gif in alike if filenames.was_there(file, gif)]
    if len(fit) == 1:
        log("i", f"Found by account, tags, length and size: {watch_url(fit[0])}")
        return fit[0]["id"]

    # Tags change on the site after the download: any video of this length then, but its
    # cover must be the first picture of the file
    others = [
        gif
        for gif in videos_with_tags(name.username, close_tags(name.username, tags)) or []
        if filenames.close(file, gif)
    ]
    if same := same_cover(file, [*fit, *alike, *others]):
        log("i", f"Found by account, length and cover: {watch_url(same)}")
        return same["id"]

    fit = fit or alike
    if not fit and len(tags) > 1:
        fit = [
            gif
            for gif in others
            if filenames.nearly_same_tags(name, tags, gif["tags"])
            and filenames.same_file(file, gif)
        ]
    if len(fit) == 1 and not pictures.ffmpeg():
        log("i", f"Found by account, tags, length and size: {watch_url(fit[0])}")
        return fit[0]["id"]
    if fit:
        # Stash takes a single answer here, but lists those of a search
        keep(choice_key(name), {"duration": file.duration, "videos": fit})
        log(
            "w",
            f"{len(fit)} video(s) can be this one: search with this scraper (Scrape query "
            "of the scene, or Tagger) to choose. "
            + " ".join(watch_url(gif) for gif in fit[:10]),
        )
    else:
        log("w", f"No video of '{name.username}' fits this file (any more)")
    return None


def id_from_account(username: str, file: filenames.File) -> str | None:
    "Without tags, only the length and the cover are left"
    videos = read_videos(username, [], FEW_PAGES)
    if isinstance(videos, int) and videos <= NO_TAG_PAGES:
        videos = read_videos(username, [], NO_TAG_PAGES)
    if videos is None:
        log("e", f"The videos of '{username}' cannot be read, account deleted?")
    elif isinstance(videos, int):
        log("w", f"No tag in the name, and '{username}' has too many videos to read")
    elif same := same_cover(file, [gif for gif in videos if filenames.close(file, gif)]):
        log("i", f"Found by account, length and cover: {watch_url(same)}")
        return same["id"]
    else:
        log("w", f"No video of '{username}' fits this file (any more)")
    return None


def close_tags(username: str, tags: list[str]) -> list[str]:
    "No tag for an account that is read whole, else the rarest one"
    return [] if isinstance(read_videos(username, [], FEW_PAGES), list) else tags[:1]


def same_cover(
    file: filenames.File, videos: list[dict[str, Any]]
) -> dict[str, Any] | None:
    videos = list({gif["id"]: gif for gif in videos if gif["poster"]}.values())
    if not videos or not (mine := pictures.first_picture(file.path)):
        return None
    # Those that were online before the file, then the nearest length
    videos.sort(
        key=lambda gif: (
            not filenames.was_there(file, gif),
            abs(file.duration - gif["duration"] - 0.03),
        )
    )
    for gif in videos[:MOST_COVERS]:
        status, cover = get(gif["poster"], {}, bytes)
        if status == 200 and (theirs := pictures.first_picture(cover)):
            if pictures.likeness(mine, theirs) >= pictures.SAME:
                return gif
    return None


def choice_key(name: filenames.Name) -> str:
    return f"choice {name.username.lower()} {' '.join(filenames.words(name.tags))}"


def candidates(name: filenames.Name) -> list[dict[str, Any]]:
    "For a search, where the file is unknown: the videos with these tags, to choose from"
    tags = filenames.split_tags(name, known_tags())
    videos = (videos_with_tags(name.username, tags) if tags else None) or []
    same = [gif for gif in videos if filenames.same_tags(name, gif["tags"])]
    # What the last scrape of a file with this name left to choose from comes first
    choice = kept(choice_key(name), 1, lambda: None) or {"duration": 0, "videos": []}
    first = {gif["id"] for gif in choice["videos"]}
    others = [gif for gif in same or videos if gif["id"] not in first]
    scenes: list[dict[str, Any]] = []
    for gif in [*choice["videos"], *others][:MOST_RESULTS]:
        seconds = gif["duration"] or 0
        fits = f"FITS the file of {choice['duration']:.2f} s - " if gif["id"] in first else ""
        scene: dict[str, Any] = {
            "title": f"{fits}{seconds:.2f} s, {gif['width']}x{gif['height']}: {', '.join(gif['tags'])}",
            "date": to_date(gif["createDate"]),
            "urls": [watch_url(gif)],
            "duration": round(seconds),
        }
        if gif["poster"]:
            scene["image"] = gif["poster"]
        scenes.append(scene)
    return scenes


def to_date(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).date().isoformat()


def extract_id(url: str) -> str | None:
    match = re.search(r"redgifs\.com/watch/(\w+)", url, re.I)
    return match[1] if match else None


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
            log("i", f"In the biography, perhaps of somebody else: {page.url}")
    return good


def to_scraped_performer(user: dict[str, Any]) -> dict[str, Any]:
    "All that Stash writes when the performer is created from the scene"
    username = user["username"]
    account = f"https://www.redgifs.com/users/{username}"
    performer: dict[str, Any] = {
        "name": username,
        "urls": [account, *official_links(user), *biography_links(user)],
    }
    if aliases := nicknames(user):
        performer["aliases"] = ", ".join(aliases)
    if details := (user.get("description") or "").strip():
        performer["details"] = details
    if picture := user.get("profileImageUrl"):
        performer["images"] = [picture]
    return performer


def to_scraped_scene(data: dict[str, Any]) -> dict[str, Any]:
    gif = data["gif"]
    user = data.get("user") or {}
    scene: dict[str, Any] = {
        "date": to_date(gif["createDate"]),
        "urls": [watch_url(gif)],
    }
    if title := gif.get("title"):
        scene["title"] = title
    if details := gif.get("description"):
        scene["details"] = details
    if tags := gif.get("tags"):
        scene["tags"] = [{"name": tag} for tag in tags]
    if duration := gif.get("duration"):
        scene["duration"] = round(duration)
    if poster := (gif.get("urls") or {}).get("poster"):
        scene["image"] = poster
    if username := user.get("username"):
        performer = to_scraped_performer(user)
        scene["performers"] = [performer]
        scene["studio"] = {
            "name": user.get("name") or username,
            "urls": performer["urls"][:1],
        }
    return scene


def scene_by_id(identifier: str | None) -> dict[str, Any] | None:
    if not identifier:
        return None
    data = fetch(f"https://api.redgifs.com/v2/gifs/{identifier.lower()}?users=yes")
    return to_scraped_scene(data) if data else None


def scene_by_fragment(fragment: dict[str, Any]) -> dict[str, Any] | None:
    # The one chosen in a search has its URL
    for url in fragment.get("urls") or []:
        if identifier := extract_id(url):
            return scene_by_id(identifier)
    if named := filenames.from_fragment(fragment):
        return scene_by_id(id_from_tags(*named))
    log("e", "The name is not 'tags Porn Gif by account': try the scraper Redgifs")
    return None


def scene_by_name(name: str) -> list[dict[str, Any]]:
    name = re.sub(r"\.(?:mp4|webm|mov|mkv|m4v)$", "", name.strip())
    if named := filenames.parse(name):
        return candidates(named)
    log("e", "Write it as in the name of the file: tags Porn Gif by account")
    return []


if __name__ == "__main__":
    asked = json.load(sys.stdin)
    if sys.argv[-1] == "scene-by-name":
        print(json.dumps(scene_by_name(asked.get("name") or "")))
    else:
        print(json.dumps(scene_by_fragment(asked)))
