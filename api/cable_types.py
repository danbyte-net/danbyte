"""Cable types (#644): what a cable takes from its type, the "Sold in" rows,
and the search that finds a type, color and length in one field.

A cable's medium (``Cable.type``) is its type's and is written onto the
cable, so lists, filters and drawings read one column. Diameter and bend
radius are read from the type while the cable has none of its own
(:func:`sizes`). Color, length and fibres are the cable's own.
"""
from __future__ import annotations

import colorsys
import re
from decimal import Decimal

from django.db import models, transaction
from django.db.models import Case, F, IntegerField, Q, Value, When

from .dcim_choices import CABLE_TYPE_CHOICES

MEDIA: dict[str, str] = {k: v for _group, items in CABLE_TYPE_CHOICES for k, v in items}

PART_FIELDS = ("part_number", "length", "length_unit", "color")
#: The most "Sold in" rows a type may have.
MAX_PARTS = 2000


# ── colors by name ──────────────────────────────────────────────────────────

#: What a person may type for a color, the name shown first.
COLOR_WORDS: dict[str, tuple[str, ...]] = {
    "red": ("red",),
    "orange": ("orange", "amber"),
    "yellow": ("yellow",),
    "green": ("green", "lime"),
    "aqua": ("aqua", "teal", "cyan", "turquoise"),
    "blue": ("blue",),
    "purple": ("purple", "violet"),
    "pink": ("pink", "magenta", "rose"),
    "brown": ("brown",),
    "black": ("black",),
    "grey": ("grey", "gray", "slate", "silver"),
    "white": ("white",),
}
_HUES = ((15, "red"), (45, "orange"), (68, "yellow"), (165, "green"), (195, "aqua"),
         (248, "blue"), (292, "purple"), (345, "pink"), (361, "red"))


def color_name(value: str | None) -> str:
    """The everyday name of a ``#rrggbb``: "blue" for every blue."""
    if not value or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return ""
    r, g, b = (int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hue, light, _sat = colorsys.rgb_to_hls(r, g, b)
    hue *= 360
    if max(r, g, b) - min(r, g, b) < 0.16:
        return "black" if light < 0.22 else "white" if light > 0.9 else "grey"
    name = next(n for top, n in _HUES if hue < top)
    if name == "orange" and light < 0.38:
        return "brown"
    return name


def _colors_named(token: str, hexes) -> list[str]:
    names = {n for n, words in COLOR_WORDS.items() if any(w.startswith(token) for w in words)}
    return [h for h in hexes if color_name(h) in names] if names else []


# ── lengths ─────────────────────────────────────────────────────────────────

def length_text(length, unit: str) -> str:
    """``2 m``, ``0.5 m``; "" without a length."""
    return f"{Decimal(length).normalize():f} {unit}" if length is not None else ""


def part_label(name: str, color: str, length, unit: str) -> str:
    """How a choice reads: ``Cat6A patch, blue, 2 m``."""
    return ", ".join(x for x in (name, color_name(color), length_text(length, unit)) if x)


_LENGTH = re.compile(r"(\d{1,6}(?:[.,]\d+)?)(m|cm|ft|in)?")
_CONVERT = {"m": ("cm", 100), "cm": ("m", Decimal("0.01")),
            "ft": ("in", 12), "in": ("ft", Decimal(1) / 12)}
_CENT = Decimal("0.01")


def _length_q(number: str, unit: str | None) -> Q:
    """The rows of one length: ``200cm`` is ``2 m`` too, a bare ``2`` is two
    of whatever unit the row has."""
    value = Decimal(number.replace(",", "."))
    if unit is None:
        return Q(length=value) if value == value.quantize(_CENT) else Q(pk__in=[])
    q = Q(length_unit=unit, length=value)
    other, factor = _CONVERT[unit]
    turned = value * factor
    # A length that has no exact match in the other unit has none there.
    if abs(turned - turned.quantize(_CENT)) < Decimal("0.0001"):
        q |= Q(length_unit=other, length=turned.quantize(_CENT))
    return q


def tokens(text: str) -> list[str]:
    """The words of a search, "2 m" as one."""
    text = re.sub(r"(\d)\s+(m|cm|ft|in)\b", r"\1\2", text.lower().strip()[:200])
    return [t for t in re.split(r"[\s;]+", text) for t in [t.strip(",")] if t][:8]


# ── the search ──────────────────────────────────────────────────────────────

#: How many of the newest cables say what was used last, and how many of
#: those choices come first.
RECENT_CABLES = 100
RECENT_SHOWN = 5
_METRES = Case(When(length_unit="cm", then=F("length") * Value(Decimal("0.01"))),
               When(length_unit="ft", then=F("length") * Value(Decimal("0.3048"))),
               When(length_unit="in", then=F("length") * Value(Decimal("0.0254"))),
               default=F("length"),
               output_field=models.DecimalField(max_digits=12, decimal_places=6))


def _text_q(token: str, prefix: str) -> Q:
    """``token`` in the name, maker or medium. A bare number only counts as
    a whole number there: "2" is not in "Cat6 25"."""
    if re.fullmatch(r"\d+", token):
        pattern = rf"(^|[^0-9]){token}([^0-9]|$)"
        return (Q(**{f"{prefix}name__iregex": pattern})
                | Q(**{f"{prefix}manufacturer__name__iregex": pattern}))
    media = [k for k, label in MEDIA.items() if token in label.lower() or token in k]
    return (Q(**{f"{prefix}name__icontains": token})
            | Q(**{f"{prefix}manufacturer__name__icontains": token})
            | Q(**{f"{prefix}medium__in": media}))


def _part_no_q(token: str) -> Q:
    if re.fullmatch(r"\d+", token):
        return Q(part_number__iregex=rf"(^|[^0-9]){token}([^0-9]|$)")
    return Q(part_number__icontains=token)


def search(types, cables, text: str, limit: int = 50) -> list[dict]:
    """The choices ``text`` finds, best first: a row for each "Sold in" row
    of ``types`` and one for each type itself.

    ``types`` and ``cables`` are what the reader may view; the newest of
    ``cables`` say what was used last. Every word of ``text`` has to fit. A
    row of the length typed comes first, then the last used, then by name,
    length and color."""
    from .models import CableTypePart
    from .natural import natural, natural_key

    words = tokens(text)
    parts = CableTypePart.objects.filter(cable_type__in=types.order_by().values("pk"))
    bare = types
    hexes = list(parts.order_by().exclude(color="").values_list("color", flat=True).distinct())
    length_fit = None
    for word in words:
        q = _text_q(word, "cable_type__") | _part_no_q(word)
        named = _colors_named(word, hexes)
        if named:
            q |= Q(color__in=named)
        m = _LENGTH.fullmatch(word)
        if m:
            length_fit = _length_q(*m.groups())
            q |= length_fit
        parts = parts.filter(q)
        bare = bare.filter(_text_q(word, ""))
    parts = parts.annotate(
        _miss=Case(When(length_fit, then=0), default=1, output_field=IntegerField())
        if length_fit is not None else Value(0, output_field=IntegerField()),
        _metres=_METRES,
    ).select_related("cable_type__manufacturer")
    bare = bare.select_related("manufacturer")

    # What was used last: the newest cables' type, color and length.
    recent: dict[tuple, int] = {}
    for key in cables.filter(cable_type__isnull=False).order_by("-created_at").values_list(
            "cable_type_id", "color", "length", "length_unit")[:RECENT_CABLES]:
        recent.setdefault((key[0], (key[1] or "").lower(), key[2], key[3]), len(recent))
    used_types = {k[0] for k in recent}

    found_parts = {p.pk: p for p in parts.order_by(
        "_miss", natural("cable_type__name"), F("_metres").asc(nulls_last=True), "color", "pk",
    )[:limit]}
    found_types = {t.pk: t for t in bare.order_by(natural("name"), "pk")[:limit]}
    if recent:
        combos = Q(pk__in=[])
        for type_id, color, length, unit in recent:
            same = Q(cable_type_id=type_id, color__iexact=color)
            combos |= same & (Q(length__isnull=True) if length is None
                              else Q(length=length, length_unit=unit))
        found_parts.update({p.pk: p for p in parts.filter(combos)})
        found_types.update({t.pk: t for t in bare.filter(pk__in=used_types)})

    rows = []
    sold = set()
    for p in found_parts.values():
        key = (p.cable_type_id, p.color.lower(), p.length, p.length_unit)
        at = recent.get(key)
        if at is None and p.length is None:
            at = next((n for k, n in recent.items() if k[:3] == key[:3]), None)
        sold.add(key)
        rows.append((p._miss, at, p.cable_type, p, p._metres))
    for t in found_types.values():
        # Used with a color or length it is not sold in: the type itself.
        at = next((n for k, n in recent.items() if k[0] == t.pk and k not in sold), None)
        rows.append((1 if length_fit is not None else 0, at, t, None, None))

    shown = sorted(r[1] for r in rows if r[1] is not None)[:RECENT_SHOWN]
    last = shown[-1] if shown else -1

    def order(row):
        miss, at, t, p, metres = row
        used = at is not None and at <= last
        return (miss, not used, at if used else 0, natural_key(t.name), p is None,
                metres is None, metres or 0, color_name(p.color) if p else "", str(p.pk if p else t.pk))

    rows.sort(key=order)
    return [_choice(t, p, recent=at is not None and at <= last)
            for _miss, at, t, p, _m in rows[:limit]]


def _choice(t, p, *, recent: bool) -> dict:
    color = p.color if p else ""
    length = p.length if p else None
    unit = p.length_unit if p else "m"
    return {
        "id": str(p.pk if p else t.pk),
        "cable_type": {"id": str(t.pk), "name": t.name},
        "label": part_label(t.name, color, length, unit),
        "manufacturer": t.manufacturer.name if t.manufacturer_id else "",
        "part_number": p.part_number if p else "",
        "medium": t.medium,
        "color": color,
        "length": f"{length.normalize():f}" if length is not None else None,
        "length_unit": unit,
        "fiber_count": t.fiber_count,
        "recent": recent,
    }


# ── the "Sold in" rows ──────────────────────────────────────────────────────

def part_lines(parts) -> list[str]:
    """One line per row, as the change log shows them."""
    return sorted(" · ".join(x for x in (p.part_number, length_text(p.length, p.length_unit),
                                         color_name(p.color) or p.color) if x)
                  for p in parts)


def save_parts(cable_type, items: list[dict]) -> None:
    """Make the type's rows exactly ``items``: one with the id of a row
    updates it, any other is new, and the rest go."""
    from .models import CableTypePart

    existing = {p.pk: p for p in cable_type.parts.all()}
    keep = {i["id"] for i in items if i.get("id") in existing}
    cable_type.parts.exclude(pk__in=keep).delete()
    new = []
    for item in items:
        values = {f: item.get(f, CableTypePart._meta.get_field(f).get_default())
                  for f in PART_FIELDS}
        part = existing.get(item.get("id"))
        if part is None:
            new.append(CableTypePart(cable_type=cable_type, **values))
        elif any(getattr(part, f) != v for f, v in values.items()):
            for f, v in values.items():
                setattr(part, f, v)
            part.save()
    CableTypePart.objects.bulk_create(new)
    getattr(cable_type, "_prefetched_objects_cache", {}).pop("parts", None)


# ── a cable and its type ────────────────────────────────────────────────────

def medium_error(cable_type, medium: str) -> str | None:
    """Why a cable of ``cable_type`` can't be ``medium``, or None."""
    if medium in ("", None, cable_type.medium):
        return None
    return f"The cable type {cable_type.name} is {MEDIA.get(cable_type.medium, cable_type.medium)}."


@transaction.atomic
def write_medium(cable_type) -> int:
    """Put the type's medium on its cables, each in its change log."""
    from audit.bulk import log_bulk_update

    from .models import Cable

    qs = Cable.objects.filter(cable_type=cable_type).exclude(type=cable_type.medium)
    rows = list(qs)
    if rows:
        Cable.objects.filter(pk__in=[c.pk for c in rows]).update(type=cable_type.medium)
        log_bulk_update(rows, {"type": cable_type.medium})
    return len(rows)


def fibre_cables(cable_type) -> int:
    """How many cables of the type have a number of fibres."""
    return cable_type.cables.filter(fiber_count__isnull=False).count()


def outer_diameter(cable) -> float | None:
    """The cable's own diameter, else its type's, else None (not known)."""
    if cable.outer_diameter_mm is not None:
        return cable.outer_diameter_mm
    return cable.cable_type.outer_diameter_mm if cable.cable_type_id else None


def min_bend(cable) -> float | None:
    """The cable's own smallest bend, else its type's, else None: then what
    its connector says counts."""
    if cable.min_bend_mm is not None:
        return cable.min_bend_mm
    return cable.cable_type.min_bend_mm if cable.cable_type_id else None


def sizes(cable, user, tenant) -> dict:
    """``{outer_diameter_mm: {value, source}, min_bend_mm: {value, source}}``.
    ``source`` is ``cable``, ``type``, ``cord`` (the 3D cord drawn at one of
    its ports) or None with no value."""
    out = {}
    cord = None
    for field, part in (("outer_diameter_mm", "jacket_mm"), ("min_bend_mm", "min_bend_mm")):
        value, source = getattr(cable, field), "cable"
        if value is None and cable.cable_type_id:
            value, source = getattr(cable.cable_type, field), "type"
        if value is None:
            if cord is None:
                cord = _cord(cable, user, tenant)
            value, source = cord.get(part), "cord"
        out[field] = {"value": value, "source": source if value is not None else None}
    return out


def _cord(cable, user, tenant) -> dict:
    from .port_plugs import port_parts

    if user is None or tenant is None:
        return {}
    for t in cable.terminations.all():
        if t.interface_id is not None:
            part = port_parts(t.interface, user, tenant)["cord_part"]
            if part and part.get("cable"):
                return part["cable"]
    return {}


# ── a type local to one site ────────────────────────────────────────────────

def point_site(kind: str, point):
    """The site id of one end's port."""
    if kind == "power_feed":
        return point.power_panel.site_id
    if kind == "circuit_termination":
        return point.site_id
    return point.device.site_id


#: Where the kinds that sit on no device keep their tenant and site.
_POINT_SITE = {"power_feed": ("power_panel__tenant", "power_panel__site_id"),
               "circuit_termination": ("circuit__tenant", "site_id")}


def usable_with(types, ports, tenant):
    """The ``types`` a cable with ends at ``ports`` (``kind:id``) may have:
    ``local_error``'s rule as a filter. A port that isn't there says nothing."""
    from . import local_use
    from .models import CableTermination

    if not local_use.applies(tenant):
        return types
    by_kind: dict = {}
    for kind, pk in ports:
        by_kind.setdefault(kind, []).append(pk)
    sites = set()
    for kind, pks in by_kind.items():
        model = CableTermination._meta.get_field(kind).related_model
        owner, site = _POINT_SITE.get(kind, ("device__tenant", "device__site_id"))
        sites.update(model.objects.filter(pk__in=pks, **{owner: tenant})
                     .order_by().values_list(site, flat=True).distinct())
    return types.filter(Q(owning_site__isnull=True) | Q(owning_site__in=sites - {None}))


def local_error(cable_type, sites, user, tenant) -> str | None:
    """Why a cable with ends at ``sites`` can't have this type: it is local
    to a site neither end is at. None when it can."""
    from . import local_use

    owner = cable_type.owning_site_id
    if owner is None or owner in sites or not local_use.applies(tenant):
        return None
    site = local_use.site_names(user, tenant, {owner}).get(owner)
    return f"{cable_type.name} is local to {site or 'another site'}."


def cable_sites(pks) -> dict:
    """``{cable pk: {site ids}}`` of the ends of ``pks``."""
    from .cable_scope import _DEVICE_POINTS
    from .models import CableTermination

    paths = [f"{f}__device__site_id" for f in _DEVICE_POINTS]
    paths += ["power_feed__power_panel__site_id", "circuit_termination__site_id"]
    out: dict = {pk: set() for pk in pks}
    for pk, *found in CableTermination.objects.filter(cable_id__in=pks).values_list(
            "cable_id", *paths):
        out[pk].update(s for s in found if s is not None)
    return out


def cables_away(cable_type, site_id) -> int:
    """How many cables of the type have no end at ``site_id``."""
    pks = list(cable_type.cables.values_list("pk", flat=True))
    return sum(site_id not in sites for sites in cable_sites(pks).values())


def in_use(n: int) -> str:
    return f"{n} cable{'s use' if n != 1 else ' uses'} this type."

