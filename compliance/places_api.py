"""``/api/compliance/places/`` - which of the tenant's roles and statuses the
rule packs mean (``compliance.places``)."""
from __future__ import annotations

from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.views import _get_active_tenant
from auth_api import rbac

from .engine import valid_pk
from .fields import REF_MODELS, ref_model
from .models import ComplianceRule
from .packs import PACKS, Resolver, apply_places, learn, place_changes

MAX_ROWS = 50
#: What a place's rows are counted by: the model, its path to the row, the word.
_COUNTED = {"devicerole": ("Device", "role", "device"),
            "status": ("Device", "status", "device"),
            "iprole": ("IPAddress", "role", "address")}


class ChoiceSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.CharField(max_length=36), required=False,
                                default=list, max_length=MAX_ROWS)
    none = serializers.BooleanField(required=False, default=False,
                                    help_text="The tenant has no such thing.")


class PlacesSerializer(serializers.Serializer):
    places = serializers.DictField(child=ChoiceSerializer())
    dry_run = serializers.BooleanField(required=False, default=False,
                                       help_text="Say what would change and save nothing.")


def _known(tenant, choices=None):
    """``[(place, resolver, rules of the pack that need it)]``, a place that
    several packs name once."""
    seen: dict = {}
    for pack in PACKS.values():
        resolver = Resolver(tenant, pack, choices)
        added = {r.pack_rule: r for r in ComplianceRule.objects.filter(
            tenant=tenant, pack=pack.key)}
        learn(pack, added.values(), resolver)
        for place in pack.places:
            rules = [(spec, added.get(spec.key)) for spec in pack.rules
                     if place.key in spec.places]
            if place.key in seen:
                seen[place.key][2].extend(rules)
            else:
                seen[place.key] = (place, resolver, rules)
    return list(seen.values())


def _count(request, tenant, kind, ids) -> dict | None:
    from django.apps import apps

    if kind not in _COUNTED:
        return None
    name, path, word = _COUNTED[kind]
    model = apps.get_model("api", name)
    if not ids:
        return {"n": 0, "of": word}
    qs = model.objects.filter(tenant=tenant, **{f"{path}__in": ids})
    return {"n": rbac.restrict_queryset(qs, request.user, tenant, model._meta.model_name,
                                        "view").count(), "of": word}


def _payload(request, tenant, known) -> list[dict]:
    from .api import ref_rows

    out = []
    for place, resolver, rules in known:
        types = sorted({t for spec, _r in rules for t in spec.types})
        state, ids = resolver.places.state(place, types)
        ref = REF_MODELS[place.kind]
        out.append({
            "key": place.key, "name": place.name, "about": place.about,
            "ref": {"model": place.kind, "api": ref.api, "badge": ref.badge, "noun": ref.noun},
            "ask": place.ask, "apart": list(place.apart), "can_lack": place.can_lack,
            "state": state, "ids": ids,
            "refs": ref_rows(place.kind, ids, tenant, request.user),
            "count": _count(request, tenant, place.kind, ids),
            "rules": [{"key": spec.key, "name": spec.name,
                       "id": str(rule.pk) if rule is not None else None}
                      for spec, rule in rules],
        })
    return out


def _checked(request, tenant, raw: dict, known) -> dict:
    """The choices as they are stored; 400 on a row that is not the tenant's
    or that the caller may not view, with the same words for both."""
    places = {p.key: (p, r) for p, r, _rules in known}
    choices, errors = {}, {}
    for key, choice in raw.items():
        if key not in places:
            errors[key] = "No such place."
            continue
        place, resolver = places[key]
        ids = [] if choice["none"] else list(dict.fromkeys(choice["ids"]))
        noun = REF_MODELS[place.kind].noun
        if choice["none"] and not place.can_lack:
            errors[key] = f"Choose at least one {noun}."
        elif not choice["none"] and not ids:
            errors[key] = f"Choose at least one {noun}."
        else:
            model = ref_model(place.kind)
            # What stands there already may be out of the caller's sight.
            new = {i for i in ids if i not in resolver.places.state(place)[1]}
            found = set() if not new or not all(valid_pk(model, i) for i in new) else {
                str(pk) for pk in rbac.restrict_queryset(
                    model.objects.filter(tenant=tenant, pk__in=new), request.user, tenant,
                    model._meta.model_name, "view").values_list("pk", flat=True)}
            if new - found:
                errors[key] = f"Not one of this tenant's {noun}{'es' if noun[-1] == 's' else 's'}."
        choices[key] = {"ids": ids, "none": choice["none"]}
    if errors:
        raise ValidationError({"places": errors})
    return choices


def _clashes(known) -> dict[str, str]:
    """Rows on two sides that must differ: ``{place key: why}``."""
    at = {p.key: (p, set(r.places.state(p)[1])) for p, r, _rules in known}
    return {key: f"Also under {at[other][0].name}. Use a role once."
            for key, (place, ids) in at.items() for other in place.apart
            if other in at and ids & at[other][1]}


@extend_schema(
    methods=["GET"], summary="What is what: the roles and statuses that rule packs mean",
    tags=["compliance"], request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
        "places: [{key, name, about, ref, state, ids, refs, count, rules}]. ``state`` is "
        "chosen, none, used (from rules already added), guess or missing.")))
@extend_schema(
    methods=["PUT"], summary="Say what is what, and bring the rules of the packs along",
    tags=["compliance"], request=PlacesSerializer,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
        "places as above; changes: [{id, name, changed, kept, reason}]; clashes: "
        "{place: why}.")))
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def compliance_places(request):
    """``PUT {"places": {key: {"ids": [...]} or {"none": true}}}`` saves the
    choices; a place that is left out stays as it is. Rules already added from a
    pack follow, except the parts edited since. ``dry_run`` only says which.

    Needs ``compliancerule.add`` or ``change``, and ``change`` on every rule
    that would follow."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    if not any(rbac.has_action(request.user, tenant, "compliancerule", a)
               for a in ("add", "change")):
        return Response(
            {"detail": "compliancerule.add or compliancerule.change required."}, status=403)
    if request.method == "GET":
        return Response({"places": _payload(request, tenant, _known(tenant))})
    ser = PlacesSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    dry = ser.validated_data["dry_run"]
    choices = _checked(request, tenant, ser.validated_data["places"], _known(tenant))
    clashes = _clashes(_known(tenant, choices))
    if clashes and not dry:
        raise ValidationError({"places": clashes})
    with transaction.atomic():
        changes = place_changes(tenant, choices) if dry else apply_places(tenant, choices)
        following = [c["rule"].pk for c in changes if c["values"]]
        if not dry and rbac.restrict_queryset(
                ComplianceRule.objects.filter(pk__in=following), request.user, tenant,
                "compliancerule", "change").count() != len(following):
            raise PermissionDenied("Rules that use this would change with it. "
                                   "You may not change them.")
    return Response({
        "places": _payload(request, tenant, _known(tenant, choices)),
        "changes": [{"id": str(c["rule"].pk), "name": c["rule"].name,
                     "changed": bool(c["values"]), "kept": c["kept"], "reason": c["reason"]}
                    for c in changes],
        "clashes": clashes})
