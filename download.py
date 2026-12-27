#!/usr/bin/env python3
"""Download and check the content for the Doomsday USB offline library.

Needs Python 3.9 or newer and nothing else.

    python3 download.py list                      show everything and its size
    python3 download.py get map-albania           download one item
    python3 download.py get maps                  download a whole group
    python3 download.py get all --to /path/usb    download everything that is ready
    python3 download.py check                     test every link without downloading
    python3 download.py verify --to /path/usb     re-check files already downloaded

Interrupted downloads continue where they stopped: run the same command again.
"""
import argparse
import hashlib
import http.client
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIWIX_CATALOGUE = "https://opds.library.kiwix.org/catalog/v2/entries"
GEOFABRIK_INDEX = "https://download.geofabrik.de/index-v1-nogeom.json"
USER_AGENT = "doomsday-usb/0.1 (+https://github.com/MartinajVisar/doomsday-usb)"
CHUNK = 1024 * 1024
TRIES = 5
RETRY_WAIT = 5  # seconds, multiplied by the attempt number
MANIFEST = "manifest.json"
CREDITS = "CREDITS.txt"


class Problem(Exception):
    """Something the user should read, without a traceback."""


# ---------- small helpers ----------

def human(size):
    if size is None:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1000


def open_url(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(request, timeout=60)


def read_url(url):
    try:
        with open_url(url) as reply:
            return reply.read()
    except OSError as error:
        raise Problem(f"Could not read {url}: {error}") from error


def file_name(url):
    name = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise Problem(f"Unexpected file name in {url}")
    return name


def hash_file(path, *algorithms):
    hashers = [hashlib.new(name) for name in algorithms]
    with open(path, "rb") as file:
        while block := file.read(CHUNK):
            for hasher in hashers:
                hasher.update(block)
    return [hasher.hexdigest() for hasher in hashers]


def find_checksum(text, length):
    match = re.search(rf"(?<![0-9a-fA-F])[0-9a-fA-F]{{{length}}}(?![0-9a-fA-F])", text)
    return match.group(0).lower() if match else None


# ---------- content list ----------

def load_items():
    return json.loads((HERE / "content.json").read_text(encoding="utf-8"))["items"]


def choose(items, names):
    chosen = []
    for name in names:
        matches = [i for i in items if name in (i["id"], i["group"]) or name == "all"]
        if not matches:
            raise Problem(f'"{name}" is not in content.json. Run "list" to see the names.')
        ready = [i for i in matches if i["status"] == "ready"]
        if not ready:
            raise Problem(f'"{name}" is planned but cannot be downloaded yet.')
        chosen += [i for i in ready if i not in chosen]
    return chosen


# ---------- finding the newest file and its checksum ----------

def find_kiwix(book):
    """Newest file for a Kiwix book such as "wikipedia_sq_all_maxi"."""
    base = book.rsplit("_", 1)[0]  # the catalogue lists the flavour (maxi, nopic) separately
    pattern = re.compile(re.escape(book) + r"_(\d{4}-\d{2})\.zim")
    newest = None
    for name in (base, book):
        query = urllib.parse.urlencode({"name": name, "count": 50})
        try:
            feed = ET.fromstring(read_url(f"{KIWIX_CATALOGUE}?{query}"))
        except ET.ParseError as error:
            raise Problem("The Kiwix catalogue sent something unreadable. Try again later.") from error
        for link in feed.iter("{http://www.w3.org/2005/Atom}link"):
            if link.get("type") != "application/x-zim":
                continue
            url = link.get("href", "").removesuffix(".meta4")
            match = pattern.fullmatch(url.rsplit("/", 1)[-1])
            if match and (newest is None or match.group(1) > newest["edition"]):
                newest = {"url": url, "edition": match.group(1)}
        if newest:
            break
    if not newest:
        raise Problem(f"Kiwix does not list a file for {book} right now.")

    # Kiwix publishes the checksum beside the file, and again inside the .meta4 file.
    checksum = None
    for ending in (".sha256", ".meta4"):
        try:
            text = read_url(newest["url"] + ending).decode("utf-8", "replace")
        except Problem:
            continue
        if checksum := find_checksum(text, 64):
            break
    return {**newest, "algorithm": "sha256", "checksum": checksum}


_geofabrik = None


def find_geofabrik(region):
    global _geofabrik
    if _geofabrik is None:
        features = json.loads(read_url(GEOFABRIK_INDEX))["features"]
        _geofabrik = {f["properties"]["id"]: f["properties"].get("urls", {}) for f in features}
    url = _geofabrik.get(region, {}).get("pbf")
    if not url:
        raise Problem(f'Geofabrik does not list a map file for "{region}".')
    # Geofabrik publishes MD5 only. It catches damaged downloads, not deliberate tampering.
    text = read_url(url + ".md5").decode("utf-8", "replace")
    return {"url": url, "edition": None, "algorithm": "md5", "checksum": find_checksum(text, 32)}


def find(item):
    fetch = item["fetch"]
    if fetch["type"] == "kiwix":
        found = find_kiwix(fetch["book"])
    elif fetch["type"] == "geofabrik":
        found = find_geofabrik(fetch["region"])
    else:
        raise Problem(f"Unknown download type for {item['id']}")
    if not found["checksum"]:
        raise Problem(f"No published checksum found for {item['id']}, so it was not downloaded.")
    if not found["url"].startswith(("https://", "http://127.0.0.1")):
        raise Problem(f"Refusing a link that is not https: {found['url']}")
    found["name"] = file_name(found["url"])
    return found


# ---------- downloading ----------

def download(found, target):
    """Download to a .part file, check it, then give it its real name."""
    part = target.with_name(target.name + ".part")
    note = target.with_name(target.name + ".part.txt")  # which version the .part belongs to
    if part.exists() and (not note.exists() or note.read_text() != found["checksum"]):
        part.unlink()
    note.write_text(found["checksum"])

    modified = None
    for attempt in range(1, TRIES + 1):
        have = part.stat().st_size if part.exists() else 0
        try:
            headers = {"Range": f"bytes={have}-"} if have else {}
            with open_url(found["url"], headers) as reply:
                if have and reply.status != 206:
                    have = 0  # the server ignored the request to continue, so start again
                length = reply.headers.get("Content-Length")
                total = have + int(length) if length else None
                modified = reply.headers.get("Last-Modified")
                free = shutil.disk_usage(target.parent).free
                if total and total - have > free:
                    raise Problem(f"Not enough space: {target.name} needs {human(total - have)} more, "
                                  f"{human(free)} is free.")
                save(reply, part, have, total)
            if total is None or part.stat().st_size == total:
                break
            raise OSError("the connection closed early")
        except urllib.error.HTTPError as error:
            if error.code == 416:
                break  # nothing left to fetch; the checksum decides if the file is good
            if error.code < 500 and error.code != 429:
                raise Problem(f"The server refused {target.name}: {error}") from error
            failure = error
        except OSError as error:
            if error.errno in (27, 28):  # file too large, disk full
                raise Problem(f"Could not write {target.name}: {error.strerror}. "
                              "A FAT32 drive cannot hold files over 4 GB; format it as exFAT.") from error
            failure = error
        except http.client.HTTPException as error:
            failure = error
        if attempt == TRIES:
            raise Problem(f"{target.name} stopped: {failure}. Run the same command to continue.")
        print(f"\n  {failure}; trying again")
        time.sleep(RETRY_WAIT * attempt)

    print("  checking...", end=" ", flush=True)
    published, sha256 = hash_file(part, found["algorithm"], "sha256")
    if published != found["checksum"]:
        part.unlink()
        note.unlink()
        raise Problem(f"{target.name} does not match its published checksum and was deleted. Try again.")
    part.replace(target)
    note.unlink()
    print("good")
    return sha256, modified


def save(reply, part, have, total):
    shown = 0
    with open(part, "ab" if have else "wb") as file:
        while block := reply.read(CHUNK):
            file.write(block)
            have += len(block)
            if time.monotonic() - shown > 0.5:
                shown = time.monotonic()
                percent = f" ({have * 100 // total}%)" if total else ""
                print(f"\r  {human(have)} of {human(total)}{percent}   ", end="", flush=True)
    print(f"\r  {human(have)} downloaded          ")


# ---------- the record kept on the stick ----------

def read_manifest(folder):
    path = folder / MANIFEST
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write_records(folder, manifest):
    temporary = folder / (MANIFEST + ".new")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(folder / MANIFEST)
    lines = ["Sources and licences for the files on this drive", ""]
    for entry in manifest.values():
        lines += [entry["title"], f"  File: {entry['file']}", f"  Edition: {entry['edition']}",
                  f"  From: {entry['url']}", f"  Licence: {entry['licence']}",
                  f"  {entry['licence_url']}", f"  Credit: {entry['credit']}", ""]
    (folder / CREDITS).write_text("\n".join(lines), encoding="utf-8")


def get(items, folder):
    folder.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest(folder)
    failed = []
    for item in items:
        print(item["title"])
        try:
            found = find(item)
            old = manifest.get(item["id"])
            if old and old["published_checksum"] == found["checksum"] and (folder / old["file"]).exists():
                print("  already have the newest version")
                continue
            target = folder / item["group"] / found["name"]
            target.parent.mkdir(exist_ok=True)
            sha256, modified = download(found, target)
            edition = found["edition"]
            if not edition:
                edition = parsedate_to_datetime(modified).date().isoformat() if modified else "unknown"
            manifest[item["id"]] = {
                "title": item["title"], "file": target.relative_to(folder).as_posix(),
                "edition": edition, "url": found["url"], "size": target.stat().st_size,
                "sha256": sha256, "published_checksum": found["checksum"],
                "licence": item["licence"], "licence_url": item["licence_url"], "credit": item["credit"],
                "downloaded": datetime.now(timezone.utc).date().isoformat(),
            }
            write_records(folder, manifest)
            if old and old["file"] != manifest[item["id"]]["file"]:
                print(f"  the older file {old['file']} is still there; delete it if you don't need it")
        except Problem as problem:
            print(f"  PROBLEM: {problem}")
            failed.append(item["id"])
    if failed:
        raise Problem("Not finished: " + ", ".join(failed))
    print(f"\nDone. Files are in {folder}")


def check(items):
    failed = 0
    for item in items:
        try:
            found = find(item)
            print(f"good     {found['name']}")
        except Problem as problem:
            print(f"PROBLEM  {item['id']}: {problem}")
            failed += 1
    if failed:
        raise Problem(f"{failed} of {len(items)} items could not be found.")
    print(f"All {len(items)} items have a file and a published checksum.")


def verify(folder):
    manifest = read_manifest(folder)
    if not manifest:
        raise Problem(f"No {MANIFEST} in {folder}, so there is nothing to check.")
    bad = 0
    for entry in manifest.values():
        path = folder / entry["file"]
        if not path.exists():
            state = "MISSING"
        elif hash_file(path, "sha256")[0] != entry["sha256"]:
            state = "DAMAGED"
        else:
            state = "good"
        bad += state != "good"
        print(f"{state:8} {entry['file']}")
    if bad:
        raise Problem(f"{bad} of {len(manifest)} files need downloading again.")
    print(f"All {len(manifest)} files are good.")


# ---------- printing the content list ----------

def show(items):
    for item in items:
        size = human(item["approx_mb"] * 1e6) if item["approx_mb"] else "?"
        print(f"{item['id']:24} {item['group']:8} {size:>9}  {item['title']}")
    total = sum(i["approx_mb"] for i in items if i["status"] == "ready")
    print(f"\nReady to download: about {human(total * 1e6)}")


def register(items):
    """The content list as Markdown. CONTENT.md is made with this."""
    def cell(item):
        size = human(item["approx_mb"] * 1e6) if item["approx_mb"] else "to be decided"
        source = f"[{item['source']}]({item['source_url']})" if item["source_url"] else item["source"]
        licence = f"[{item['licence']}]({item['licence_url']})" if item.get("licence_url") else item["licence"]
        return f"| {item['title']} | {', '.join(item['languages'])} | {size} | {source} | {licence} | {item['to_check']} |"

    head = ["| Item | Languages | Approx. size | Source | Licence | Still to check |", "|---|---|---|---|---|---|"]
    ready = [i for i in items if i["status"] == "ready"]
    planned = [i for i in items if i["status"] == "planned"]
    total = human(sum(i["approx_mb"] for i in ready) * 1e6)
    return "\n".join([
        "# Content and licence list", "",
        "Made from `content.json` with `python3 download.py register > CONTENT.md`. "
        "Edit `content.json`, not this file.", "",
        "Sizes are approximate and change with each edition. The exact edition, date and checksum of every "
        "downloaded file are saved in `manifest.json` next to the files.", "",
        "## Ready to download", "",
        f"`download.py` can fetch these. Together they are about {total}.", "",
        *head, *map(cell, ready), "",
        "## Planned or under consideration", "",
        "Nothing here is included until its licence is confirmed.", "",
        *head, *map(cell, planned), "",
        "## Left out", "",
        "- Pirated books or films, weapon or explosive instructions, and unsourced claims",
        "- iFixit and wikiHow, unless they give permission",
        "- Current school textbooks, unless the publisher gives permission", ""])


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show all items")
    commands.add_parser("check", help="test every link without downloading")
    commands.add_parser("register", help="print the content list as Markdown")
    getter = commands.add_parser("get", help="download items")
    getter.add_argument("names", nargs="+", metavar="name", help="an item, a group (library, maps) or all")
    checker = commands.add_parser("verify", help="re-check downloaded files")
    for command in (getter, checker):
        command.add_argument("--to", type=Path, default=Path("usb-content"), metavar="folder",
                             help="where the files go (default: usb-content)")
    options = parser.parse_args(arguments)
    try:
        if options.command == "list":
            show(load_items())
        elif options.command == "check":
            check(choose(load_items(), ["all"]))
        elif options.command == "register":
            print(register(load_items()), end="")
        elif options.command == "get":
            get(choose(load_items(), options.names), options.to)
        else:
            verify(options.to)
    except Problem as problem:
        print(f"\n{problem}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Run the same command to continue.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
