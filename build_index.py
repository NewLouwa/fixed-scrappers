"""Builds what Stash reads as a scraper source: index.yml and one zip per folder of scrapers/.
Run it after each change and commit the result: python build_index.py"""
import hashlib
import io
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "stable"
OUT.mkdir(exist_ok=True)
old = (OUT / "index.yml").read_text(encoding="utf-8") if (OUT / "index.yml").exists() else ""
entries = []
for folder in sorted(p for p in (ROOT / "scrapers").iterdir() if p.is_dir()):
    files = sorted(
        p for p in folder.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and not p.name.endswith("cache.json")
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for file in files:
            # Fixed date and line ends: the same files always give the same zip
            info = zipfile.ZipInfo(file.relative_to(folder).as_posix(), (2020, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            data = file.read_bytes()
            z.writestr(info, data.replace(b"\r\n", b"\n") if file.suffix in (".py", ".yml") else data)
    data = buffer.getvalue()
    sha = hashlib.sha256(data).hexdigest()
    (OUT / f"{folder.name}.zip").write_bytes(data)
    text = (folder / f"{folder.name}.yml").read_text(encoding="utf-8")
    name = re.search(r"^name:\s*\"?([^\"\n]+)", text, re.M)[1].strip()
    requires = re.search(r"^# requires:\s*(.+)$", text, re.M)
    known = re.search(rf'date: "([^"]+)"\n  path: {re.escape(folder.name)}\.zip\n  sha256: {sha}', old)
    date = known[1] if known else datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    entry = f'- id: {folder.name}\n  name: {name}\n  version: {sha[:8]}\n  date: "{date}"\n  path: {folder.name}.zip\n  sha256: {sha}\n'
    if requires:
        entry += "  requires:\n" + "".join(f"    - {r.strip()}\n" for r in requires[1].split(","))
    entries.append(entry)
(OUT / "index.yml").write_text("\n".join(entries), encoding="utf-8", newline="\n")
print(len(entries), "scraper(s)")
