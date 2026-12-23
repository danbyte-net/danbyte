"""The telling things about a change, for somebody who decides on it without
opening it: two or three facts in words about what is added or deleted, and
between which devices a cable runs. What changes on an edit says itself."""
from __future__ import annotations

from .models import PlannedChangeKind
from .planned_changes import model_for_label

#: The fields that say most about a thing, best first. The ones that point at
#: another object read by its name alone, the others with their label.
TELLING = ("description", "device_type", "role", "vlan_id", "site", "rack", "status", "tags",
           "u_height", "manufacturer", "provider", "type", "tenant_group", "vlan", "vrf")
_PLAIN = frozenset({"description", "device_type", "role", "site", "rack", "manufacturer",
                    "provider", "tags", "type"})
MOST = 3


def _key(name: str) -> str:
    return name.removesuffix("_ids").removesuffix("_id") if name != "vlan_id" else name


def _say(key, label, value) -> str:
    text = value if key in _PLAIN else f"{label} {value}"
    return text if len(text) <= 120 else f"{text[:119].rstrip()}…"


class facts:  # noqa: N801 - called like the function it is
    """``facts(rows)`` reads what it needs once; then per change
    ``of(pc, display)`` and ``of.between(pc)``."""

    def __init__(self, rows):
        self._gone = self._deleted(rows)
        self._ends = self._cables(rows)

    def __call__(self, pc, display) -> list[str]:
        if pc.kind == PlannedChangeKind.UPDATE:
            return []
        found = {_key(d["field"]): (d["label"], d["to"]) for d in display if d["to"]}
        if pc.kind == PlannedChangeKind.DELETE:
            found = self._gone.get(pc.pk, {})
        # Its name says some of it already: "99 Management".
        named = {pc.title, *pc.title.split()}
        out = [_say(k, *found[k]) for k in TELLING if k in found and found[k][1] not in named]
        if not out and pc.kind != PlannedChangeKind.DELETE:
            out = [f"{label} {to}" for k, (label, to) in found.items()
                   if to != pc.title and k not in ("name", "a", "b")]
        return out[:MOST]

    def between(self, pc) -> list[str]:
        """The names of the devices at a new cable's two ends."""
        return self._ends.get(pc.pk, [])

    @staticmethod
    def _deleted(rows) -> dict:
        """What is deleted, as it is now; gone once the set is merged."""
        from api.field_labels import label_for_name

        by_model: dict = {}
        for pc in rows:
            if pc.kind == PlannedChangeKind.DELETE:
                by_model.setdefault(model_for_label(pc.object_type), []).append(pc)
        out = {}
        for model, some in by_model.items():
            if model is None:
                continue
            from .change_sets import pk_in

            fields = {f.name: f for f in model._meta.concrete_fields if f.name in TELLING}
            links = [n for n, f in fields.items() if f.is_relation]
            live = {o.pk: o for o in model._base_manager.select_related(*links).filter(
                pk__in=[pk_in(model, pc.object_id) for pc in some])}
            for pc in some:
                obj = live.get(pk_in(model, pc.object_id))
                if obj is not None:
                    out[pc.pk] = {n: (label_for_name(n), str(v)) for n in fields
                                  if (v := getattr(obj, n)) not in (None, "")}
        return out

    @staticmethod
    def _cables(rows) -> dict:
        from django.core.exceptions import FieldDoesNotExist

        from api.models import CableTermination

        cables = [pc for pc in rows if pc.object_type == "api.cable"
                  and pc.kind == PlannedChangeKind.CREATE]
        if not cables:
            return {}
        # A port that comes with a new device is named by that device.
        on = {r["id"]: pc.title for pc in rows if pc.object_type == "api.device"
              for r in (pc.made or {}).get("rows", [])}
        ends, asked = {}, {}
        for pc in cables:
            sides = [(e.get("kind"), str(e.get("id"))) for side in ("a", "b")
                     for e in (pc.payload or {}).get(side) or [] if isinstance(e, dict)]
            ends[pc.pk] = sides
            for kind, pk in sides:
                if pk not in on:
                    asked.setdefault(kind, set()).add(pk)
        for kind, pks in asked.items():
            try:
                model = CableTermination._meta.get_field(kind).related_model
                model._meta.get_field("device")
            except (FieldDoesNotExist, AttributeError, TypeError):
                continue
            on.update({str(pk): name for pk, name in model.objects.filter(
                pk__in=pks).values_list("pk", "device__name")})
        return {pk: sorted({on[i] for _k, i in sides if i in on})
                for pk, sides in ends.items()}
