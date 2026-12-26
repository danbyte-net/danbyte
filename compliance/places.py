"""Places: what a rule pack needs to know about a tenant's own catalogs (#580).

Danbyte cannot know what people call their switches. A pack names a *place*,
such as the access switches, says what it means and by which words it may be
guessed. What stands there is the tenant's: :class:`CompliancePlace` keeps the
rows it chose, or that it has none. The next pack that names the same place
asks nothing.

A place belongs to a pack's description (``packs.Pack.places``) and holds
nothing but plain values, so that a pack read from a file can bring its own.

:class:`Places` finds the rows, in this order:

* ``chosen`` - what the tenant chose, or ``none``;
* ``used`` - what the pack's rules here already say, from before it was asked;
* ``guess`` - rows with one of the place's words. Where the place is asked for
  (``ask``), a guess is only filled in for the user to confirm;
* ``missing`` - nothing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

CHOSEN, NONE, USED, GUESS, MISSING = "chosen", "none", "used", "guess", "missing"


@dataclass(frozen=True)
class Place:
    key: str
    name: str
    #: One line on what belongs there.
    about: str
    #: The catalog, a key of ``fields.REF_MODELS``.
    kind: str
    #: What it may be guessed by: a word of the name or slug where the user
    #: confirms it (``ask``), else the whole of it.
    words: tuple[str, ...]
    #: Why a rule cannot be added without it.
    missing: str
    #: Words that say it is something else: an access *point* is no switch.
    but_not: tuple[str, ...] = ()
    #: The user confirms it. Off for what Danbyte seeds itself.
    ask: bool = False
    #: Places that may not hold the same row.
    apart: tuple[str, ...] = ()
    #: Else the default status of the object type.
    default_status: bool = False
    #: The user may say there is none.
    can_lack: bool = True

    def fits(self, name: str, slug: str) -> bool:
        for text in (name, slug):
            found = re.findall(r"[^\W_]+", (text or "").lower())
            if self.ask and set(found) & set(self.but_not):
                return False
        for text in (name, slug):
            found = re.findall(r"[^\W_]+", (text or "").lower())
            if set(found) & set(self.words) if self.ask else " ".join(found) in self.words:
                return True
        return False


class Places:
    """The rows behind the places of one tenant. ``choices``: tried instead of
    the stored ones, ``{key: {"ids": [...], "none": bool}}``."""

    def __init__(self, tenant, choices: dict | None = None):
        from .models import CompliancePlace

        self.tenant = tenant
        self.choices = {p.place: {"ids": list(p.chosen), "none": p.none}
                        for p in CompliancePlace.objects.filter(tenant=tenant)}
        self.choices |= choices or {}
        #: ``{key: ids}`` the added rules already use.
        self.used: dict[str, list[str]] = {}
        self._rows: dict[str, list] = {}

    def rows(self, kind: str) -> list:
        """The tenant's rows of a catalog, read once."""
        if kind not in self._rows:
            from .fields import ref_model

            only = ["id", "name", "slug"]
            if kind == "status":
                only += ["available_to", "default_for"]
            self._rows[kind] = list(
                ref_model(kind).objects.filter(tenant=self.tenant).only(*only).order_by("name"))
        return self._rows[kind]

    def state(self, place: Place, types=()) -> tuple[str, list[str]]:
        """``(state, ids)``. A chosen row that was deleted is left out."""
        choice = self.choices.get(place.key)
        if choice is not None:
            if choice["none"]:
                return NONE, []
            found = self._existing(place, choice["ids"], types)
            return (CHOSEN, found) if found else (MISSING, [])
        found = self._existing(place, self.used.get(place.key) or (), types)
        if found:
            return USED, found
        found = self._guess(place, types)
        return (GUESS, found) if found else (MISSING, [])

    def _existing(self, place, ids, types) -> list[str]:
        have = {str(r.pk): r for r in self.rows(place.kind)}
        found = [i for i in ids if i in have]
        if place.kind == "status" and types:
            found = [i for i in found if set(types) & set(have[i].available_to or ())]
        return found

    def _guess(self, place: Place, types) -> list[str]:
        rows = self.rows(place.kind)
        named = [r for r in rows if place.fits(r.name, r.slug)]
        if place.kind != "status":
            return [str(r.pk) for r in named]
        out: list[str] = []
        for t in types or sorted({t for r in rows for t in r.available_to or ()}):
            row = next((r for r in named if t in (r.available_to or ())), None)
            if row is None and place.default_status:
                row = next((r for r in rows if t in (r.default_for or ())), None)
            if row is not None and str(row.pk) not in out:
                out.append(str(row.pk))
        return out
