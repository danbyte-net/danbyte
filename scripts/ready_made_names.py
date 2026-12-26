#!/usr/bin/env python3
"""Refresh the names that the ready-made rules are checked against (#616).

A developer step. Run it after changing ``compliance/ready_made.py``, or to see
whether a program got a new name:

    python3 -I scripts/ready_made_names.py DIR
    .venv/bin/python manage.py test compliance.tests_ready_made

DIR keeps the downloads: the winget index, the package lists of Debian and Ubuntu,
and the manifests of the programs. Empty it to download them again. Everything comes
from public lists. Never add names by hand from a real installation.

For each program, ``compliance/testdata/ready_made_names.json`` holds the names that are
the program ("it") and the ones that only begin alike ("other"). A name in the file
keeps its side and is never removed: older versions are still installed somewhere. A
new name goes where the list puts it, and new ones under "it" are printed. Read those:
if one is another program, make the name narrower and move the name to "other".
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import re
import sqlite3
import sys
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "compliance/testdata/ready_made_names.json"
WINGET = "https://cdn.winget.microsoft.com/cache/source.msix"
LINUX = {
    "debian.txt.gz": "https://packages.debian.org/stable/allpackages?format=txt.gz",
    "ubuntu.txt.gz": "https://packages.ubuntu.com/noble/allpackages?format=txt.gz",
}
MANIFESTS = "https://raw.githubusercontent.com/microsoft/winget-pkgs/master/manifests"
#: Names that begin alike, for one entry.
MOST = 60


@dataclass
class Entry:
    key: str
    proof: str
    names: set


def download(url: str, to: Path) -> Path:
    if not to.exists():
        req = urllib.request.Request(url, headers={"User-Agent": "ready-made-names"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        to.write_bytes(data)
    return to


def entries():
    spec = importlib.util.spec_from_file_location(
        "ready_made", ROOT / "compliance/ready_made.py")
    module = sys.modules["ready_made"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    found = {}
    for program in (p for use in module.USES for line in use.programs for p in line.all()):
        names = (*program.windows, *program.linux, *(n for _y, n in program.years))
        if names:
            found.setdefault(program.key, Entry(program.key, program.proof, set())).names.update(
                names)
    return list(found.values())


def winget_index(folder: Path):
    """The package names, and the versions of each package."""
    db = folder / "index.db"
    if not db.exists():
        with zipfile.ZipFile(download(WINGET, folder / "source.msix")) as z:
            db.write_bytes(z.read("Public/index.db"))
    con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    names = {r[0] for r in con.execute("select name from names")}
    versions: dict[str, set] = {}
    for package, version in con.execute(
            "select i.id, v.version from manifest m join ids i on i.rowid = m.id "
            "join versions v on v.rowid = m.version"):
        versions.setdefault(package, set()).add(version)
    return names, versions


def newest(versions) -> str:
    return max(versions, key=lambda v: [int(n) for n in re.findall(r"\d+", v)])


def names_in_windows(package: str, versions: dict, folder: Path) -> set[str]:
    """The names Windows shows for a package, where its manifest has them."""
    if package not in versions:
        print(f"not in winget any more: {package}")
        return set()
    version = newest(versions[package])
    url = "/".join((MANIFESTS, package[0].lower(), package.replace(".", "/"), version,
                    f"{package}.installer.yaml"))
    try:
        text = download(url, folder / f"{package}-{version}.yaml").read_text()
    except urllib.error.HTTPError as exc:
        print(f"no manifest for {package} {version}: {exc.code}")
        return set()
    return {n.strip().strip("'\"") for n in re.findall(r"\bDisplayName: (.+)", text)}


def linux_names(folder: Path) -> set[str]:
    found = set()
    for name, url in LINUX.items():
        with gzip.open(download(url, folder / name), "rt", errors="replace") as lines:
            found |= {m[1] for line in lines if (m := re.match(r"([a-z0-9][a-z0-9+.-]+) ", line))}
    return found


def pattern(name: str) -> re.Pattern:
    return re.compile(".*".join(map(re.escape, name.split("*"))), re.I)


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    listed = entries()
    windows, versions = winget_index(folder)
    packages = sorted({e.proof.partition(":")[2] for e in listed
                       if e.proof.startswith(("winget:", "file:"))})
    with ThreadPoolExecutor(8) as pool:
        for found in pool.map(lambda p: names_in_windows(p, versions, folder), packages):
            windows |= found
    names = sorted(windows | linux_names(folder))
    plain = {n: re.sub(r"[^a-z0-9 -]", "", n.lower()) for n in names}
    before = json.loads(OUT.read_text()) if OUT.exists() else {}
    after, new = {}, 0
    for e in listed:
        old = before.get(e.key, {"it": [], "other": []})
        known = {*old["it"], *old["other"]}
        own = [pattern(p) for p in sorted(e.names)]
        begins = tuple(w for p in sorted(e.names)
                       if len(w := re.sub(r"[^a-z0-9]", "", p.split()[0].lower())) >= 3)
        it = [n for n in names if n not in known and any(p.fullmatch(n) for p in own)]
        alike = [n for n in names if n not in known and n not in it
                 and begins and plain[n].startswith(begins)]
        other = alike[:max(0, MOST - len(old["other"]))]
        for name in it:
            print(f"new for {e.key}: {name}")
        new += len(it) + len(other)
        after[e.key] = {"it": sorted({*old["it"], *it}),
                        "other": sorted({*old["other"], *other})}
    OUT.write_text(json.dumps(after, indent=0, ensure_ascii=False) + "\n")
    print(f"{len(after)} programs, {new} new names")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
