#!/usr/bin/env python3
"""Build the public docs of every version into one folder of static files.

    scripts/docs_versions.py --out ~/docs-out --next HEAD

Each release has the docs that fit it in git, so this takes them from its tag:
one version for each 0.x, from its last final release. The newest is ``latest``.
``--next`` adds a commit that isn't released yet. In the folder:

- ``latest/``, ``0.20/``, ``next/``: a version each. The number of the newest
  is there too, so that a link to it goes on working when a newer one is out.
- ``versions.json``: what the switch at the top of the page reads.
- ``index.html``: sends a visitor to ``latest/``.

A version is built again only when its docs, the tool or this script changed.
An installation serves its own docs, which always fit. It has no switch, only a
link at the bottom to the public ones.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
#: The first release whose docs are worth keeping.
FIRST = (0, 17)
FINAL = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
KEY = ".built"
#: The line at the top in quieter colors than the theme's, and room for every version.
CSS = """
.md-banner--warning { background-color: #fef3c7; color: #3f3f46; }
[data-md-color-scheme="slate"] .md-banner--warning { background-color: #2a2110; color: #e4e4e7; }
[data-md-color-scheme="slate"] .md-banner--warning a { color: #7dd3fc; }
.md-version:hover .md-version__list, .md-version:focus-within .md-version__list { max-height: 70vh; }
"""
#: The theme's own copy fails on a relative address, and the line then shows late.
OUTDATED = """<script>
(function () {
  var line = document.querySelector("[data-md-component=outdated]")
  if (line && __md_get("__outdated", sessionStorage, new URL("{{ base_url }}", location)) === true) line.hidden = false
})()
</script>
"""


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def releases() -> dict[tuple[int, int], str]:
    """``{(0, 21): "v0.21.1"}``: the last final release of each 0.x, oldest first."""
    last: dict[tuple[int, int], tuple[int, str]] = {}
    for tag in git("tag", "--list", "v*").decode().split():
        if (m := FINAL.match(tag)) and (at := (int(m[1]), int(m[2]))) >= FIRST:
            last[at] = max(last.get(at, (-1, "")), (int(m[3]), tag))
    return {at: tag for at, (_, tag) in sorted(last.items())}


def number(at: tuple[int, int]) -> str:
    return f"{at[0]}.{at[1]}"


def banner(name: str, newest: str) -> str:
    """The line at the top. The switch handles its link, so it stays on the page."""
    latest = f'<a href="{{{{ base_url }}}}/../latest/">The latest is {newest}</a>'
    if name == "next":
        return f"This is for a version that isn't out yet. {latest}."
    return f"You read the docs for {html.escape(name)}. {latest}."


def configure(src: Path, folder: str, name: str, newest: str, site: str) -> None:
    """Turn on the theme's switch in a copy of the docs."""
    path = src / "zensical.toml"
    text = path.read_text()
    text = text.replace("[project]\n", f'[project]\nsite_url = "{site}/{folder}/"\n', 1)
    text = re.sub(r" <a [^>]*>Docs of other versions</a>", "", text)
    text = text.replace("[project.theme]\n", '[project.theme]\ncustom_dir = "overrides"\n', 1)
    path.write_text(text + '\n[project.extra.version]\nprovider = "mike"\ndefault = "latest"\n')
    page = '{% extends "base.html" %}'
    if folder != "latest":
        page += "{% block outdated %}" + banner(name, newest) + "{% endblock %}"
    if folder == "next":
        page += '{% block extrahead %}<meta name="robots" content="noindex">{% endblock %}'
    (src / "overrides/partials/javascripts").mkdir(parents=True)
    (src / "overrides/main.html").write_text(page)
    (src / "overrides/partials/javascripts/outdated.html").write_text(OUTDATED)
    with (src / "docs/stylesheets/extra.css").open("a") as sheet:
        sheet.write(CSS)


def build(ref: str, folder: str, name: str, newest: str, site: str, out: Path) -> bool:
    """One version into ``out/folder``. False when it is there already."""
    commit = git("rev-parse", f"{ref}^{{commit}}").decode().strip()
    trees = git("rev-parse", f"{commit}:docs", f"{commit}:zensical.toml").decode()
    made_with = trees + version("zensical") + name + newest + site + Path(__file__).read_text()
    key = hashlib.sha256(made_with.encode()).hexdigest()
    target = out / folder
    if (target / KEY).exists() and (target / KEY).read_text() == key:
        return False
    with tempfile.TemporaryDirectory(prefix="danbyte-docs-") as tmp:
        src = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(git("archive", commit, "docs", "zensical.toml"))) as tar:
            tar.extractall(src, filter="data")
        configure(src, folder, name, newest, site)
        tool = Path(sys.executable).with_name("zensical")
        run = subprocess.run([tool, "build", "--clean"], cwd=src, capture_output=True, text=True)
        if run.returncode or not (src / "site/index.html").exists():
            raise SystemExit(f"{ref}: the docs can't be built.\n{run.stdout}{run.stderr}")
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(src / "site", target)
    (target / KEY).write_text(key)
    return True


def canonical(out: Path, folder: str, site: str) -> None:
    """Tell search engines to show the page of ``latest``, where it has one."""
    for page in (out / folder).rglob("*.html"):
        at = page.relative_to(out / folder)
        shown = "latest" if (out / "latest" / at).exists() else folder
        where = str(at)[: -len("index.html")] if at.name == "index.html" else str(at)
        tag = f'<link rel="canonical" href="{site}/{shown}/{where}">'
        text = page.read_text()
        new = re.sub(r'<link rel="?canonical"? href=[^>]*>', lambda _, t=tag: t, text, count=1)
        if new != text:
            page.write_text(new)


def problems(out: Path, folders: list[str]) -> list[str]:
    """What keeps the switch from working, and links to files that aren't there."""
    errors = set()
    for folder in folders:
        root = (out / folder).resolve()
        if not (root / "sitemap.xml").exists():
            errors.add(f"{folder}: has no sitemap.xml, so the switch can't find the same page")
        page = (root / "index.html").read_text()
        if '"provider":"mike"' not in re.sub(r"\s", "", page):
            errors.add(f"{folder}: the switch is off")
        if folder != "latest" and "../latest/" not in page:
            errors.add(f"{folder}: has no line that it isn't the latest")
        for path in root.rglob("*.html"):
            for link in re.findall(r'<(?:a|link|script|img)\b[^>]*?\b(?:href|src)="?([^"\s>#?]+)', path.read_text()):
                if re.match(r"[a-z]+:|/", link):
                    continue
                to = (path.parent / link).resolve()
                if to.is_relative_to(root) and not to.exists():
                    errors.add(f"{path.relative_to(root.parent)}: {link} is missing")
    return sorted(errors)


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--out", type=Path, required=True, help="folder for the result, kept between runs")
    ask.add_argument("--next", metavar="REF", help="a commit that isn't released, for next/")
    ask.add_argument("--site", default="https://docs.danbyte.net", help="the public address of the folder")
    args = ask.parse_args()
    out, site = args.out.expanduser().resolve(), args.site.rstrip("/")
    if out.is_relative_to(ROOT):
        raise SystemExit("Choose a folder outside the repository.")
    out.mkdir(parents=True, exist_ok=True)

    found = releases()
    if not found:
        raise SystemExit("No release tags here. Get them with: git fetch --tags")
    newest = number(max(found))
    todo = [(tag, "latest" if number(at) == newest else number(at), number(at)) for at, tag in found.items()]
    shown = [{"version": folder, "title": f"{name} (latest)" if folder == "latest" else name,
              "aliases": [name] if folder == "latest" else []} for _, folder, name in reversed(todo)]
    if args.next:
        init = git("show", f"{args.next}:danbyte/__init__.py").decode()
        coming = re.search(r'__version__ = "(\d+)\.(\d+)', init)
        if coming and (int(coming[1]), int(coming[2])) > max(found):
            todo.append((args.next, "next", "next"))
            shown.insert(0, {"version": "next", "title": f"{coming[1]}.{coming[2]} (not out yet)", "aliases": []})
        else:
            print(f"{args.next} is {newest} or older, so there is no next/.")

    for ref, folder, name in todo:
        made = build(ref, folder, name, newest, site, out)
        print(f"{folder:7} from {ref}: {'built' if made else 'as it was'}", flush=True)
    folders = [folder for _, folder, _ in todo]
    for folder in folders:
        canonical(out, folder, site)
    if "next" not in folders:
        shutil.rmtree(out / "next", ignore_errors=True)
    shutil.rmtree(out / newest, ignore_errors=True)
    shutil.copytree(out / "latest", out / newest, ignore=shutil.ignore_patterns(KEY))

    (out / "versions.json").write_text(json.dumps(shown, indent=2) + "\n")
    (out / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Danbyte docs</title>'
        f'<link rel="canonical" href="{site}/latest/"><meta http-equiv="refresh" content="0; url=latest/">'
        '<p><a href="latest/">Danbyte docs</a></p></html>\n')
    wrong = problems(out, folders)
    print("\n".join(wrong) or "The switch is on everywhere, and no link leads nowhere.")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
