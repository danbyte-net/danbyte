"""Where a setting lives, for the assistant.

The SPA declares every settings page and card in
``frontend/src/lib/settings-catalog.json`` - one file, because two languages
read it. The sidebar, the hub grid and the settings search are built from it
there; this module reads the same file so "where do I turn on LDAP sync?"
answers with the page a person can actually open, rather than a URL an
assistant guessed at.

Reading the SPA's file rather than keeping a Python copy is the whole point:
a copy drifts, and a wrong path is worse than no answer.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from django.conf import settings

CATALOG = Path(settings.BASE_DIR) / "frontend" / "src" / "lib" / "settings-catalog.json"


@lru_cache(maxsize=1)
def _catalog() -> dict:
    """The catalog, or an empty one where the SPA source is not deployed.

    A packaged install ships the built assets, not `src/`, so this must
    degrade rather than raise - the tool then says it cannot look settings
    up, which is honest, instead of 500ing a whole conversation.
    """
    try:
        return json.loads(CATALOG.read_text())
    except (OSError, ValueError):
        return {"groups": [], "pages": [], "cards": []}


def available() -> bool:
    return bool(_catalog()["pages"])


# Words that carry no signal in "where do I set the timezone". The search in
# the UI drops the same ones (frontend/src/lib/settings-catalog.ts).
_NOISE = {
    "the", "a", "an", "is", "are", "do", "does", "how", "where", "what", "can", "set",
    "change", "turn", "for", "of", "to", "in", "on", "my", "our", "we", "i", "it",
    "this", "that", "and", "with", "settings", "setting", "danbyte", "not",
}


def _split(text: str) -> list[str]:
    return "".join(c if c.isalnum() else " " for c in text.lower()).split()


def _words(text: str) -> list[str]:
    return [w for w in _split(text) if len(w) > 1 and w not in _NOISE]


@lru_cache(maxsize=1)
def _known() -> frozenset[str]:
    """Every whole word of the catalog."""
    data = _catalog()
    return frozenset(
        w for key in ("cards", "pages", "elsewhere") for e in data.get(key, [])
        for text in (e["label"], *e["keywords"]) for w in _split(text))


def _begins(word: str, typed: str) -> bool:
    """``cert`` finds *certificate*; ``logo``, whole already, not *logout*."""
    if not word.startswith(typed):
        return False
    return typed not in _known() or word[len(typed):] in ("", "s", "es", "ed", "ing")


def _score(query: str, entry: dict) -> int:
    """How well a query matches, best-first, by the rules of the search in the
    UI (``scoreOf``): a word in the name counts for more than one behind it.

    Unlike there a word may be missing: "how do I get ldap sync going" is a
    question, not a search term. A match on more of them ranks higher.
    """
    words = _words(query)
    if not words:
        return 0
    behind = [*entry["keywords"], *entry.get("fields", [])]
    levels = (
        (_split(entry["label"]), 30),
        ([w for text in behind for w in _split(text)], 12),
        (_split(entry["description"]), 4),
    )
    score = matched = 0
    for word in words:
        best = 0
        for has, worth in levels:
            if word in has:
                best = max(best, worth + 6)
            elif any(_begins(w, word) for w in has):
                best = max(best, worth)
        score += best
        matched += bool(best)
    if not matched:
        return 0
    score = score * matched // (len(words) ** 2)
    if _words(entry["label"]) == words:
        score += 60
    elif any(_words(text) == words for text in behind):
        score += 24
    return score + 1


def card_url(card: dict, page: dict) -> str:
    """The card's address. It opens on the level that counts by itself."""
    return card.get("to") or f"{page['to']}#{anchor(card['label'])}"


def _elsewhere_url(entry: dict) -> str:
    """Where an entry outside Settings is; a window opens from the user menu."""
    if not entry.get("to"):
        return ""
    return entry["to"] + (f"?tab={entry['tab']}" if entry.get("tab") else "")


def find(query: str, limit: int = 8) -> list[dict]:
    """Settings matching ``query``, best first.

    Cards come back with the page they sit on and the anchor that scrolls to
    them, so an answer can hand over a link a person can click.
    """
    data = _catalog()
    pages = {p["key"]: p for p in data["pages"]}
    hits: list[tuple[int, dict]] = []

    for card in data["cards"]:
        page = pages.get(card["page"])
        score = _score(query, card) if page else 0
        if score:
            hits.append((score + 2, {  # a card is more specific than its page
                "setting": card["label"],
                "what": card["description"],
                "page": page["label"],
                "url": card_url(card, page),
                "scopes": card["scopes"],
                **({"who": card["who"]} if card.get("who") else {}),
            }))

    for page in data["pages"]:
        score = _score(query, page)
        if score:
            hits.append((score, {
                "setting": page["label"],
                "what": page["description"],
                "page": page["label"],
                "url": page["to"],
                "scopes": page["scopes"],
            }))

    # Looked for in Settings, and in the menu instead.
    for entry in data.get("elsewhere", []):
        score = _score(query, entry)
        if score:
            hits.append((score, {
                "setting": entry["label"],
                "what": entry["description"],
                "page": "the main menu",
                "url": _elsewhere_url(entry),
                "scopes": [],
            }))

    hits.sort(key=lambda h: -h[0])
    return [h[1] for h in hits[:limit]]


def anchor(label: str) -> str:
    """The id a card renders with - mirrors `cardAnchor` in settings-card.tsx."""
    out = []
    for ch in label.lower().replace("&", " and "):
        out.append(ch if ch.isalnum() else "-")
    slug = "".join(out)
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug.strip("-")
