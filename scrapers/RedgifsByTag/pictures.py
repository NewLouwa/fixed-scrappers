"""
Is the cover of a video on the site the first picture of a file? With the ffmpeg of Stash.
The same video gives nearly 1, another one of the same person far less
"""

import shutil
import subprocess
from pathlib import Path

SIDE = 32  # pixels: enough to tell two videos apart, too few to see the compression
SAME = 0.98


def ffmpeg() -> str | None:
    "The one of the system, or the one Stash downloaded beside its settings"
    if found := shutil.which("ffmpeg"):
        return found
    for folder in (Path(__file__).absolute().parents[2], Path.home() / ".stash"):
        for name in ("ffmpeg", "ffmpeg.exe"):
            if (folder / name).is_file():
                return str(folder / name)
    return None


def first_picture(source: str | bytes) -> bytes | None:
    "In grey and very small. From the path of a video, or from the bytes of a picture"
    if not (program := ffmpeg()):
        return None
    data = source if isinstance(source, bytes) else None
    try:
        done = subprocess.run(
            [program, "-v", "error", "-i", "-" if data else str(source)]
            + ["-vf", f"scale={SIDE}:{SIDE}:flags=area,format=gray"]
            + ["-frames:v", "1", "-f", "rawvideo", "-"],
            input=data,
            stdin=None if data else subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if len(done.stdout) == SIDE * SIDE else None


def likeness(one: bytes, other: bytes) -> float:
    "1 for the same picture, around 0 for two that have nothing in common"
    a = [value - sum(one) / len(one) for value in one]
    b = [value - sum(other) / len(other) for value in other]
    size = (sum(x * x for x in a) * sum(y * y for y in b)) ** 0.5
    return sum(x * y for x, y in zip(a, b)) / size if size else 0.0
