"""
Files named after the title of a RedGIFs page, as some downloaders do:
"Amateur_Beach_Big_Hat_Porn_Gif_by_someone___RedGIFs_2.mp4"

There is no ID in such a name, but the tags of the video and its account. The length,
the size and the date of the file then tell which video of the account it is.
Nothing here asks the site anything
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

TITLE = re.compile(
    r"^(?P<tags>.+?)[\s_]+Porn[\s_]+Gifs?[\s_]+by[\s_](?P<user>.+?)"
    r"(?:(?:___|[\s_]*\|[\s_]*|\s+)RedGIFs(?:[\s_]*\(?\d+\)?)?)?$",
    re.I,
)
LONGEST_TAG = 8  # words


class Name(NamedTuple):
    username: str
    tags: str  # as written in the name, "..." stands for what a long name lost


class File(NamedTuple):
    duration: float
    width: int
    height: int
    modified: float | None


def parse(text: str) -> Name | None:
    if not (match := TITLE.match(text.strip())):
        return None
    username = re.sub(r"\s", "_", match["user"].strip())
    if not re.fullmatch(r"[\w.-]+", username):
        return None
    return Name(username, match["tags"])


def from_fragment(fragment: dict[str, Any]) -> tuple[Name, File | None] | None:
    "The name and what Stash knows about the file, the title only without a file"
    for file in fragment.get("files") or []:
        if name := parse(Path(file.get("path") or "").stem):
            try:
                found = File(
                    float(file["duration"]), int(file["width"]), int(file["height"]), None
                )
            except (KeyError, TypeError, ValueError):
                return name, None
            try:
                modified = datetime.fromisoformat(
                    file["mod_time"].replace("Z", "+00:00")
                ).timestamp()
            except (AttributeError, KeyError, ValueError):
                return name, found
            return name, found._replace(modified=modified)
    title = re.sub(r"\.\w{2,4}$", "", fragment.get("title") or "")
    if name := parse(title):
        return name, None
    return None


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


def split_tags(name: Name, known: dict[str, int]) -> list[str]:
    """
    The tags of a name, the rarest first. A name does not say where a tag ends ("Cum_In_Mouth"),
    the tags of the site do: as few words left over as possible, then as few tags.
    What touches the cut of a long name is left out
    """
    spelled: dict[tuple[str, ...], str] = {}
    for tag in sorted(known, key=lambda tag: -known[tag]):
        if "," not in tag:
            spelled.setdefault(tuple(words(tag)), tag)

    def split(part: list[str]) -> list[str]:
        best: list[tuple[int, int, list[str]]] = [(0, 0, [])]
        for end in range(1, len(part) + 1):
            left, count, tags = best[end - 1]
            choices = [(left + 1, count, tags)]
            for start in range(max(0, end - LONGEST_TAG), end):
                if tag := spelled.get(tuple(part[start:end])):
                    left, count, tags = best[start]
                    choices.append((left, count + 1, [*tags, tag]))
            best.append(min(choices, key=lambda choice: choice[:2]))
        return best[-1][2]

    before, cut, after = name.tags.partition("...")
    if cut:
        tags = split(words(before)[:-1])[:-1] + split(words(after)[1:])[1:]
    else:
        tags = split(words(before))
    return sorted(dict.fromkeys(tags), key=lambda tag: known[tag])


def same_tags(name: Name, tags: list[str]) -> bool:
    every = "".join(words(" ".join(tags)))
    before, cut, after = ("".join(words(part)) for part in name.tags.partition("..."))
    if "..." not in name.tags:
        return before == every
    return (
        len(every) > len(before) + len(after)
        and every.startswith(before)
        and every.endswith(after)
    )


def nearly_same_tags(name: Name, mine: list[str], tags: list[str]) -> bool:
    "One tag changed on the site since the download, at least four others did not"
    old = {" ".join(words(tag)) for tag in mine}
    new = {" ".join(words(tag)) for tag in tags}
    if len(old & new) < 4 or len(old - new) > 1:
        return False
    return "..." in name.tags or len(new - old) <= 1


def same_file(file: File, gif: dict[str, Any]) -> bool:
    "A downloaded file is 0 to 0.04 second longer than what the site says"
    return (
        bool(gif["duration"])
        and -0.02 <= file.duration - gif["duration"] <= 0.06
        and (file.width, file.height) == (gif["width"], gif["height"])
    )


def was_there(file: File, gif: dict[str, Any]) -> bool:
    "Nobody downloads a video before it is online: later, it was posted again. A day for the clocks"
    return file.modified is None or gif["createDate"] <= file.modified + 86400
