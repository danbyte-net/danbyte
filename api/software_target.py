"""Software target (#395): the version a device or VM runs against the version
it should run.

``on``       the object's ``software_version`` equals its target;
``off``      both are set and they differ;
``unknown``  no version recorded, or no target (or no platform).

A device's platform is its effective platform: its own, else its device
type's. A VM has only its own.

The target is a :class:`~api.models.PlatformTarget` of that platform whose
device type, role and site all fit the object (an empty one fits all), else
the platform's ``target_version``. Of several, one with a device type goes
before one with a role, and a role before a site (:data:`MATCH`). A platform
has one target per combination, so two are never equal.

The rule is here twice. A list, a filter or a rule asks the database
(:func:`annotate`); the rows of a page look their target up in what one query
read (:class:`Targets`). ``tests_platform_software`` holds the two to the same
answer.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from django.db.models import Case, CharField, Count, F, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce

STATES = ("on", "off", "unknown")

#: What a target can name, the strongest first.
MATCH = ("device_type", "role", "site")
_IDS = tuple(f"{m}_id" for m in MATCH)


@dataclass(frozen=True)
class Target:
    version: str
    #: Which of :data:`MATCH` the target names; empty = the platform's own.
    matches: tuple[str, ...] = ()


def platform_of(obj):
    """The platform the object's version is judged against."""
    p = getattr(obj, "platform", None)
    if p is None and getattr(obj, "device_type_id", None):
        p = obj.device_type.platform
    return p


class Targets:
    """The targets of a tenant, or of one platform, read in one query."""

    #: Every way to leave some of an object's ids out, the best target first.
    _TRIES = tuple(product((True, False), repeat=len(MATCH)))

    def __init__(self, **scope):
        from .models import PlatformTarget

        self._by_key = {
            tuple(key): version
            for *key, version in PlatformTarget.objects.filter(**scope).order_by()
            .values_list("platform_id", *_IDS, "version")
        }

    def of(self, obj) -> Target | None:
        platform = platform_of(obj)
        if platform is None:
            return None
        if self._by_key:
            ids = [getattr(obj, i, None) for i in _IDS]
            for named in self._TRIES:
                key = (platform.pk, *(i if n else None for i, n in zip(ids, named, strict=True)))
                version = self._by_key.get(key)
                if version:
                    return Target(version, tuple(
                        m for m, i in zip(MATCH, key[1:], strict=True) if i))
        return Target(platform.target_version) if platform.target_version else None


def target_of(obj) -> str:
    """The object's target, "" for none: from :func:`annotate` when the row
    came with it, else one query."""
    known = getattr(obj, "_software_target", None)
    if known is not None:
        return known
    platform = platform_of(obj)
    if platform is None:
        return ""
    found = Targets(platform_id=platform.pk).of(obj)
    return found.version if found else ""


def state_for(version: str | None, target: str | None) -> str:
    if not version or not target:
        return "unknown"
    return "on" if version == target else "off"


def describe(obj) -> str:
    """One line for a result: ``Running 17.9.4a, target 17.9.5``."""
    version = obj.software_version or ""
    target = target_of(obj)
    running = f"Running {version}" if version else "No version recorded"
    return f"{running}, target {target}" if target else f"{running}, no target"


def mark_manual(attrs, instance) -> None:
    """A person changing the version through the API makes it theirs: the
    integration stamp goes, so no sync overwrites it (#451 adds the source)."""
    from .software_versions import mark_manual as _mark

    _mark(attrs, instance)


def _target_expr(model):
    from .models import PlatformTarget

    if model._meta.model_name == "device":
        # The device's own platform wins even when it has no target.
        platform = Coalesce(OuterRef("platform_id"), OuterRef("device_type__platform_id"))
        own = Case(
            When(platform__isnull=False, then=F("platform__target_version")),
            default=Coalesce(F("device_type__platform__target_version"), Value("")),
            output_field=CharField(),
        )
        has = MATCH
    else:
        platform = OuterRef("platform_id")
        own = Coalesce(F("platform__target_version"), Value(""), output_field=CharField())
        has = ("role", "site")
    fits = Q(platform_id=platform)
    for name in MATCH:
        fit = Q(**{f"{name}__isnull": True})
        if name in has:
            fit |= Q(**{f"{name}_id": OuterRef(f"{name}_id")})
        fits &= fit
    # All that is left in a column is the object's own id or null.
    best = PlatformTarget.objects.filter(fits).order_by(
        *(F(i).desc(nulls_last=True) for i in _IDS)).values("version")[:1]
    return Coalesce(Subquery(best), own, output_field=CharField())


def runs_q(model, platform_id) -> Q:
    """The rows whose version is judged against this platform."""
    q = Q(platform_id=platform_id)
    if model._meta.model_name == "device":
        q |= Q(platform__isnull=True, device_type__platform_id=platform_id)
    return q


def state_q(state: str) -> Q:
    """A filter on a queryset annotated by :func:`annotate`."""
    known = ~Q(software_version="") & ~Q(_software_target="")
    if state == "on":
        return known & Q(software_version=F("_software_target"))
    if state == "off":
        return known & ~Q(software_version=F("_software_target"))
    if state == "unknown":
        return ~known
    raise ValueError(state)


def annotate(qs):
    return qs.annotate(_software_target=_target_expr(qs.model))


def grouped(qs) -> list[tuple[str, str, int]]:
    """``[(running version, target, how many)]`` of a device or VM queryset."""
    return list(
        annotate(qs).order_by().values("software_version", "_software_target")
        .annotate(_n=Count("pk")).values_list("software_version", "_software_target", "_n")
    )


def count_states(qs, request=None) -> dict[str, int]:
    """How many are in each state. The target is worked out once per row, not
    once per state and mention."""
    out = dict.fromkeys(STATES, 0)
    for version, target, n in grouped(qs):
        out[state_for(version, target)] += n
    return out


def apply_filter(qs, request):
    """``?software_target=on|off|unknown`` on a device or VM list; an unknown
    value is a 400."""
    raw = request.query_params.get("software_target") if request else None
    if not raw:
        return qs
    from rest_framework.exceptions import ValidationError

    if raw not in STATES:
        raise ValidationError({"software_target": f"One of {', '.join(STATES)}."})
    return annotate(qs).filter(state_q(raw))


def payload(obj, context) -> dict | None:
    """``software_target`` on a device or VM: null without a target. The
    targets are read once per serializer, whatever the number of rows."""
    platform = platform_of(obj)
    if platform is None:
        return None
    # One object needs its platform's only.
    one = getattr(context.get("view"), "action", None) == "retrieve"
    scope = {"platform_id": platform.pk} if one else {"tenant_id": obj.tenant_id}
    read = context.setdefault("_software_targets", {})
    key = tuple(scope.items())
    targets = read.get(key)
    if targets is None:
        targets = read[key] = Targets(**scope)
    found = targets.of(obj)
    if found is None:
        return None
    return {
        "version": found.version,
        "state": state_for(obj.software_version, found.version),
        "platform": {"id": str(platform.pk), "name": platform.name},
        "matches": list(found.matches),
    }
