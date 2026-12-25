"""
Pictures from the faces that a Face Gallery server found in the videos of one account.
Only reads: Face Gallery on the local network, and the video files of Stash.
"""

import subprocess
import time
from base64 import b64encode
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

import requests
from py_common import log
from py_common.deps import ensure_requirements

ensure_requirements("PIL:Pillow")

from PIL import Image, ImageChops, ImageFilter, ImageStat

LIMIT = 25  # seconds for all the pictures
PEOPLE = 4  # when an account shows several people
LOOKED_AT = 12  # faces compared for one person


class Gallery:
    def __init__(self, address: str):
        self.address = address
        self.end = time.monotonic() + LIMIT

    def get(self, path: str, **params: Any) -> requests.Response:
        left = self.end - time.monotonic()
        if left <= 0:
            raise TimeoutError("Face Gallery is slow")
        response = requests.get(
            f"{self.address}/gallery/api/{path}", params=params, timeout=left
        )
        response.raise_for_status()
        return response

    def picture(self, path: str) -> Image.Image:
        return Image.open(BytesIO(self.get(path).content)).convert("RGB")


def find_faces(
    address: str, username: str, count: int
) -> tuple[list[list[str]], bool]:
    """
    For each person on the videos, the pictures of their face, the sharpest first.
    And False when these are only faces seen once, that nothing puts together
    """
    if count < 1:
        return [], True
    gallery = Gallery(address)
    key = "".join(c for c in username.casefold() if c.isalnum()) or username
    try:
        found = gallery.get("workspace/accounts/people", id=key).json()
    except requests.HTTPError as error:
        if error.response.status_code == 404:  # no video of this account
            return [], True
        raise
    if found.get("missing"):
        log.info(
            f"Face Gallery still has {found['missing']} face(s) of this account to read: "
            "more pictures in a few minutes"
        )
    paths = {video["scene"]: video["path"] for video in found["videos"]}
    people = [p for p in found["people"] if p["videos"]]
    # The men beside her, unless there is nobody else
    people = [p for p in people if not p["man"]] or people
    people = people[:PEOPLE]
    sure = bool(people)
    if not sure:
        alone = [
            {"scene": video["scene"], "img": face}
            for video in found.get("rest") or []
            for face in video["faces"][:1]
        ]
        if not alone:
            return [], True
        people = [{"videos": alone}]
    each = count if len(people) == 1 else max(1, count // len(people))
    out = []
    for person in people:
        faces = []
        for video in person["videos"][:LOOKED_AT]:
            face = video["img"]
            try:
                small = gallery.picture(f"harvest/image/{quote(face, safe='')}")
            except (requests.RequestException, OSError) as error:
                log.debug(f"Face left out: {type(error).__name__}")
                continue
            faces.append((sharpness(small), face, paths.get(video["scene"], ""), small))
        faces.sort(key=lambda f: -f[0])
        pictures = []
        for _, face, path, small in faces[:each]:
            try:
                large = portrait(gallery, face, path)
            except Exception as error:  # the small one is always there
                log.debug(f"No large picture: {type(error).__name__}: {error}")
                large = None
            pictures.append(data_url(large or small))
        if pictures:
            out.append(pictures)
    return out, sure or not out


def sharpness(face: Image.Image) -> float:
    "At one size for all, so that a small face counts as less sharp"
    edges = face.convert("L").resize((160, 160)).filter(ImageFilter.FIND_EDGES)
    return ImageStat.Stat(edges.crop((4, 4, 156, 156))).var[0]


def portrait(gallery: Gallery, face: str, path: str) -> Image.Image | None:
    "The same moment read again in the video, at its full size, around the face"
    stem = PurePosixPath(path).stem
    items = gallery.get("harvest/pending", src=stem, limit=200).json()["items"]
    note = next((i for i in items if i["id"] == face), None)
    if not note or note.get("timecode_sec") is None:
        return None
    seen = gallery.picture(f"harvest/source/{quote(face, safe='')}")
    left = max(1.0, gallery.end - time.monotonic())
    command = ["ffmpeg", "-v", "error", "-ss", str(float(note["timecode_sec"]))]
    command += ["-i", path, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"]
    run = subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True, timeout=min(left, 10)
    )
    if not run.stdout:
        return None
    full = Image.open(BytesIO(run.stdout)).convert("RGB")
    if not same_moment(seen, full):
        return None
    scale = full.width / seen.width
    box = note["bbox"]
    x, y, w, h = (float(box[k]) * scale for k in "xywh")
    return around(full, x + w / 2, y + h / 2, h)


def same_moment(a: Image.Image, b: Image.Image) -> bool:
    if abs(a.width / a.height - b.width / b.height) > 0.03:
        return False
    a, b = (i.convert("L").resize((48, 48)) for i in (a, b))
    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0] < 10


def around(image: Image.Image, x: float, y: float, face: float) -> Image.Image:
    "Head and shoulders, 2 by 3 like the pictures of performers in Stash"
    unit = min(face * 1.1, image.width / 2, image.height / 3)
    width, height = unit * 2, unit * 3
    left = min(max(x - width / 2, 0), image.width - width)
    top = min(max(y - height * 0.42, 0), image.height - height)
    out = image.crop(tuple(round(v) for v in (left, top, left + width, top + height)))
    out.thumbnail((1000, 1500))
    return out


def data_url(image: Image.Image) -> str:
    data = BytesIO()
    image.save(data, "JPEG", quality=92)
    return "data:image/jpeg;base64," + b64encode(data.getvalue()).decode()
