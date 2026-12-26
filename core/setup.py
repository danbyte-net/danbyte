"""First-time setup wizard and the getting-started list - SPA JSON endpoints
(docs/features/onboarding.md).

``/api/setup/`` reads and saves the wizard's choices. Two scopes, each with
the right its settings page takes:

- **Deployment** (``online``, ``auto_update_enabled``, and the look of users
  who picked none: ``default_theme``, ``default_menu_style``): deployment admins
  (``can_manage_deployment``, as Settings → Updates). Written through
  :class:`core.deployment.DeploymentSettingsSerializer`, so the same
  validation and the same change-log entry as that page.
- **Tenant** (``interests``, ``netbox_import``): tenant admins
  (``can_manage_admin`` in the active tenant), stored in
  ``TenantSettings.onboarding_state``.

Nothing here holds a secret. The wizard's other steps (first site, who
manages the sites, packs, integrations) call the endpoints their own pages use.

``/api/setup/checklist/`` is the getting-started list (core.setup_checklist).
"""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auth_api.permissions import can_manage_admin, can_manage_deployment

from .models import DeploymentSettings, TenantSettings
from .setup_checklist import INTEREST_IDS, INTERESTS, checklist, dismissed_by

LOOK_FIELDS = ("default_theme", "default_menu_style")
DEPLOYMENT_FIELDS = ("online", "auto_update_enabled", *LOOK_FIELDS)
TENANT_FIELDS = ("interests", "netbox_import")


def _tenant(request):
    from api.views import _get_active_tenant

    return _get_active_tenant(request)


def _may_add_site(user, tenant) -> bool:
    from auth_api import rbac

    return tenant is not None and rbac.has_action(user, tenant, "site", "add")


def _state(ts: TenantSettings | None) -> dict:
    raw = ts.onboarding_state if ts is not None else None
    return dict(raw) if isinstance(raw, dict) else {}


def setup_payload(request) -> dict:
    """What the wizard shows this user: the scopes they may edit with their
    current values, the steps that follows from, and whether it opens by
    itself."""
    from api.models import Site

    user = request.user
    tenant = _tenant(request)
    dep_admin = can_manage_deployment(user)
    ten_admin = tenant is not None and can_manage_admin(user, tenant)
    dep = DeploymentSettings.load()
    ts = TenantSettings.objects.filter(tenant=tenant).first() if tenant else None
    state = _state(ts)
    dismissed = bool(ts and ts.onboarding_dismissed)
    has_sites = tenant is not None and Site.objects.filter(tenant=tenant).exists()
    add_site = _may_add_site(user, tenant)

    if dep_admin and dep.setup_completed_at is None:
        auto_open = "deployment"
    elif ten_admin and add_site and not dismissed and not has_sites:
        auto_open = "tenant"
    else:
        auto_open = None

    steps = ["welcome"]
    if dep_admin:
        steps.append("connectivity")
    if ten_admin:
        steps.append("use")
    if add_site:
        steps.append("site")
    from auth_api.site_access import choice_of, may_set_up

    access = may_set_up(user, tenant)
    if access:
        steps.append("access")
    if tenant is not None:
        from api.model_pack_install import may_install

        if may_install(user, tenant):
            steps.append("library")
    if ten_admin:
        steps.append("integrations")
    steps.append("done")

    out = {
        "auto_open": auto_open,
        "steps": steps,
        "deployment": None,
        "tenant": None,
        "interest_choices": [{"id": i, "label": label} for i, label in INTERESTS],
    }
    if dep_admin:
        out["deployment"] = {
            "completed_at": dep.setup_completed_at.isoformat() if dep.setup_completed_at
            else None,
            "online": not dep.disable_update_check,
            "auto_update_enabled": bool(dep.auto_update_enabled),
            **{f: getattr(dep, f) for f in LOOK_FIELDS},
        }
    if ten_admin:
        out["tenant"] = {
            "dismissed": dismissed,
            "has_sites": has_sites,
            "interests": [i for i in state.get("interests") or [] if i in INTEREST_IDS],
            "netbox_import": bool(state.get("netbox_import")),
            "site_access": choice_of(state) if access else None,
        }
    return out


def _bool(errors, data, key):
    val = data[key]
    if not isinstance(val, bool):
        errors[key] = ["true or false."]
    return val


def _deployment_changes(data: dict):
    """The Welcome and Connectivity steps as a validated Settings → Updates serializer
    (unsaved), or its field errors."""
    from .deployment import DeploymentSettingsSerializer

    errors: dict = {}
    changes: dict = {f: data[f] for f in LOOK_FIELDS if f in data}
    obj = DeploymentSettings.load()
    if "online" in data:
        online = _bool(errors, data, "online")
        if isinstance(online, bool):
            changes["disable_update_check"] = not online
            # Airgapped means no auto-update either (core.auto_upgrade).
            if not online:
                changes["auto_update_enabled"] = False
    if "auto_update_enabled" in data:
        auto = _bool(errors, data, "auto_update_enabled")
        if isinstance(auto, bool):
            offline = changes.get("disable_update_check", obj.disable_update_check)
            if auto and offline:
                errors["auto_update_enabled"] = [
                    "Automatic updates need Online: an offline install never "
                    "contacts the release repo."]
            elif not offline:
                changes["auto_update_enabled"] = auto
    if errors:
        return None, errors
    ser = DeploymentSettingsSerializer(obj, data=changes, partial=True)
    if not ser.is_valid():
        return None, dict(ser.errors)
    return ser, {}


def _tenant_changes(data: dict):
    errors: dict = {}
    changes: dict = {}
    if "interests" in data:
        raw = data["interests"]
        if not isinstance(raw, list) or not all(isinstance(i, str) for i in raw):
            errors["interests"] = ["A list of ids: " + ", ".join(INTEREST_IDS) + "."]
        else:
            bad = [i for i in raw if i not in INTEREST_IDS]
            if bad:
                errors["interests"] = [f"Not a choice: {', '.join(bad[:5])}. Choose from "
                                       + ", ".join(INTEREST_IDS) + "."]
            else:
                changes["interests"] = [i for i in INTEREST_IDS if i in raw]
    if "netbox_import" in data:
        val = _bool(errors, data, "netbox_import")
        if isinstance(val, bool):
            changes["netbox_import"] = val
    return changes, errors


def _apply_tenant(tenant, changes: dict) -> None:
    if not changes:
        return
    with transaction.atomic():
        TenantSettings.objects.get_or_create(tenant=tenant)
        ts = TenantSettings.objects.select_for_update().get(tenant=tenant)
        state = _state(ts)
        if all(state.get(k) == v for k, v in changes.items()):
            return
        state.update(changes)
        ts.onboarding_state = state
        # save() rather than update(): the change log records it.
        ts.save()


@extend_schema(
    methods=["GET"],
    summary="First-time setup: the steps this user may edit and their values",
    tags=["setup"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="`{auto_open, steps, deployment, tenant, interest_choices}`; "
        "`deployment` and `tenant` are null for a user who may not edit them.",
    ),
)
@extend_schema(
    methods=["POST"],
    summary="First-time setup: save one step's choices",
    tags=["setup"],
    request=OpenApiTypes.OBJECT,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The GET payload after the save. 400 with field errors; 403 "
        "for a scope the user may not edit.",
    ),
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def setup_state(request):
    if request.method == "GET":
        return Response(setup_payload(request))
    data = request.data
    if not isinstance(data, dict):
        return Response({"detail": "Send a JSON object."}, status=400)
    unknown = [k for k in data if k not in DEPLOYMENT_FIELDS + TENANT_FIELDS]
    if unknown:
        return Response({k: ["Unknown field."] for k in unknown}, status=400)
    dep_part = {k: data[k] for k in DEPLOYMENT_FIELDS if k in data}
    ten_part = {k: data[k] for k in TENANT_FIELDS if k in data}
    tenant = _tenant(request)
    if dep_part and not can_manage_deployment(request.user):
        return Response({"detail": "Only administrators of all tenants can change "
                                   "this."}, status=403)
    if ten_part:
        if tenant is None:
            return Response({"detail": "No active tenant."}, status=400)
        if not can_manage_admin(request.user, tenant):
            return Response({"detail": "Only tenant administrators can do this."}, status=403)
    # Validate both before writing either, so a bad field changes nothing.
    errors: dict = {}
    ser = changes = None
    if dep_part:
        ser, err = _deployment_changes(dep_part)
        errors.update(err)
    if ten_part:
        changes, err = _tenant_changes(ten_part)
        errors.update(err)
    if errors:
        return Response(errors, status=400)
    if ser is not None and ser.validated_data:
        ser.save()
    if changes:
        _apply_tenant(tenant, changes)
    return Response(setup_payload(request))


@extend_schema(
    summary="First-time setup: finish or skip the wizard",
    tags=["setup"],
    request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT,
                              description="The GET /api/setup/ payload."),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def setup_complete(request):
    """Close the wizard for good: the deployment's setup is complete (for a
    deployment admin) and this tenant's wizard is dismissed (for any member,
    as ``/api/onboarding/`` does). Idempotent."""
    if can_manage_deployment(request.user):
        dep = DeploymentSettings.load()
        if dep.setup_completed_at is None:
            dep.setup_completed_at = timezone.now()
            dep.save()
    tenant = _tenant(request)
    if tenant is not None:
        ts = TenantSettings.for_tenant(tenant)
        if not ts.onboarding_dismissed:
            ts.onboarding_dismissed = True
            ts.save()
    return Response(setup_payload(request))


def checklist_payload(request) -> dict:
    tenant = _tenant(request)
    items = checklist(request.user, tenant)
    return {
        "items": items,
        "done": sum(1 for i in items if i["done"]),
        "total": len(items),
        "dismissed": bool(tenant is not None and dismissed_by(request.user, tenant)),
    }


@extend_schema(
    summary="Getting started: the recommended next steps for this user",
    tags=["setup"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="`{items: [{id, title, detail, to, docs, done}], done, total, "
        "dismissed}` - only items the user may act on.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def setup_checklist(request):
    return Response(checklist_payload(request))


@extend_schema(
    summary="Getting started: hide the list, or show it again",
    tags=["setup"],
    request=OpenApiTypes.OBJECT,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT,
                              description="The GET /api/setup/checklist/ payload."),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def setup_checklist_dismiss(request):
    """``{"dismissed": true}`` (the default) hides the list for this user in
    the active tenant; ``false`` shows it again."""
    tenant = _tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)
    data = request.data if isinstance(request.data, dict) else None
    if data is None:
        return Response({"detail": "Send a JSON object."}, status=400)
    unknown = [k for k in data if k != "dismissed"]
    if unknown:
        return Response({k: ["Unknown field."] for k in unknown}, status=400)
    want = data.get("dismissed", True)
    if not isinstance(want, bool):
        return Response({"dismissed": ["true or false."]}, status=400)
    with transaction.atomic():
        TenantSettings.objects.get_or_create(tenant=tenant)
        ts = TenantSettings.objects.select_for_update().get(tenant=tenant)
        state = _state(ts)
        ids = [i for i in state.get("checklist_dismissed") or [] if isinstance(i, int)]
        has = request.user.pk in ids
        if want != has:
            ids = [*ids, request.user.pk] if want else [i for i in ids if i != request.user.pk]
            state["checklist_dismissed"] = ids
            ts.onboarding_state = state
            ts.save()
    return Response(checklist_payload(request))
