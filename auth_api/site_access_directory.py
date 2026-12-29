"""Directory and SSO groups of the local IT groups (docs/access/local-it.md,
"From AD or SSO").

The groups made by ``auth_api.site_access`` get their members the way any group
does: an :class:`LDAPGroupMapping` or :class:`SsoGroupMapping` names a directory
group (DN) or an IdP group value, and every sign-in replaces the person's groups
with the mapped set (``auth_api.ldap.sync_user_groups``,
``auth_api.sso._apply_profile_and_groups``). This module only offers those same
mappings for the tenant's site groups, from the site's Access tab and from the
site access setup.

* Who may manage a source is decided exactly as on its own settings endpoint:
  the deployment directory and SSO providers take deployment admin rights
  (``can_manage_deployment``), the tenant's own directory takes
  ``can_manage_admin`` in that tenant. A source nobody here may manage is not
  shown, and neither are its mappings.
* Only this tenant's site groups, at sites the caller can see, are offered.
* A tenant's own directory or provider may only map a group whose grants are all
  limited to this tenant (``group_is_tenant_safe``), as on the settings page and
  again at every sign-in.
* A group that can make superusers is mapped only by somebody who can
  (``auth_api.superuser_guard``).
* Nothing here makes a superuser: mappings are made with ``grants_superuser``
  off, and one that has it is left to the settings page.
"""
from __future__ import annotations

from dataclasses import dataclass

from django.db import IntegrityError, transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import IdentityProvider, LDAPGroupMapping, SiteAccessGroup, SsoGroupMapping

DEPLOYMENT_LDAP = "ldap"
TENANT_LDAP = "tenant_ldap"
SSO = "sso:"
HEAD_OFFICE = "head_office"
MAX_VALUE = LDAPGroupMapping._meta.get_field("ldap_group_dn").max_length


class Refused(Exception):
    """Field errors that undo the whole request."""

    def __init__(self, errors: dict):
        super().__init__(errors)
        self.errors = errors


@dataclass
class Source:
    key: str
    name: str
    kind: str  # "ldap" | "sso"
    tenant: object | None  # the tenant a tenant-scoped source belongs to
    configured: bool
    provider: IdentityProvider | None = None
    may_give: bool = False  # the caller can make superusers

    def payload(self) -> dict:
        return {"id": self.key, "kind": self.kind, "name": self.name}

    def mappings(self):
        if self.kind == "sso":
            return SsoGroupMapping.objects.filter(provider=self.provider)
        return LDAPGroupMapping.objects.filter(tenant=self.tenant)

    def clean(self, value) -> tuple[str, str | None]:
        """The value to store, or an error."""
        if not isinstance(value, str) or not value.strip():
            return "", "Enter a group."
        value = value.strip()
        if len(value) > MAX_VALUE:
            return "", f"At most {MAX_VALUE} characters."
        if self.kind == "ldap" and "=" not in value:
            return "", "The group's full DN, e.g. CN=North IT,OU=Groups,DC=example,DC=com."
        return value, None

    def find(self, value: str):
        """The mapping of ``value`` here; sign-in compares without case."""
        field = "idp_group" if self.kind == "sso" else "ldap_group_dn"
        return self.mappings().select_related("group").filter(
            **{f"{field}__iexact": value}).first()

    def why_not(self, group) -> str | None:
        """Why this source's people can't come into ``group``."""
        from .ldap import group_is_tenant_safe
        from .superuser_guard import group_refused, new_strong_groups

        if self.tenant is not None and not group_is_tenant_safe(group, self.tenant):
            return f"{group.name} has rights outside this tenant."
        if not self.may_give and new_strong_groups([group]):
            return group_refused([group.name])
        return None

    def create(self, group, value: str):
        if self.kind == "sso":
            return SsoGroupMapping.objects.create(
                provider=self.provider, idp_group=value, group=group, grants_superuser=False)
        return LDAPGroupMapping.objects.create(
            tenant=self.tenant, ldap_group_dn=value, ldap_group_cn=_cn(value), group=group,
            grants_superuser=False)


def _cn(dn: str) -> str:
    first = dn.split(",", 1)[0].strip()
    key, _, val = first.partition("=")
    return val.strip()[:255] if key.strip().lower() == "cn" else ""


def sources(user, tenant) -> list[Source]:
    """Every source ``user`` may manage mappings of, configured or not."""
    from core.models import DeploymentSettings, TenantSettings

    from .permissions import can_grant_superuser, can_manage_admin, can_manage_deployment

    out = []
    deployment_admin = can_manage_deployment(user)
    if deployment_admin:
        dep = DeploymentSettings.load()
        out.append(Source(DEPLOYMENT_LDAP, "Directory", "ldap", None,
                          bool(dep.ldap_enabled and dep.ldap_server_uri)))
    if can_manage_admin(user, tenant):
        ts = TenantSettings.objects.filter(tenant=tenant).first()
        out.append(Source(TENANT_LDAP, f"{tenant.name} directory", "ldap", tenant,
                          bool(ts and ts.override_ldap and ts.ldap_enabled
                               and ts.ldap_server_uri)))
    if deployment_admin:
        from django.db.models import Q

        for p in IdentityProvider.objects.filter(Q(tenant__isnull=True) | Q(tenant=tenant)):
            out.append(Source(f"{SSO}{p.pk}", p.name, "sso", p.tenant, p.enabled, p))
    may_give = can_grant_superuser(user)
    for s in out:
        s.may_give = may_give
    return out


def source_for(user, tenant, key) -> Source | None:
    """A configured source ``user`` may manage, by its key."""
    for s in sources(user, tenant):
        if s.key == key and s.configured:
            return s
    return None


def site_groups(user, tenant, site=None):
    """This tenant's site groups at sites ``user`` can see; with ``site``, that
    site's group and Head office."""
    from django.db.models import Q

    from .site_access import _viewable_sites

    seen = _viewable_sites(user, tenant)
    if site is not None:
        seen = seen.filter(pk=site.pk)
    return SiteAccessGroup.objects.filter(tenant=tenant).filter(
        Q(site__isnull=True) | Q(site__in=seen.values("pk"))
    ).select_related("group", "site").order_by("site__name", "group__name")


def _ref(source: Source, m) -> str:
    return f"{'sso' if source.kind == 'sso' else 'ldap'}:{m.pk}"


def _listing(user, tenant, site=None) -> dict:
    mine = sources(user, tenant)
    if not mine:
        return {"sources": [], "groups": []}
    rows = list(site_groups(user, tenant, site))
    ids = [r.group_id for r in rows]
    found = {gid: [] for gid in ids}
    for s in mine:
        qs = s.mappings().filter(group_id__in=ids, grants_superuser=False)
        for m in qs.order_by("pk"):
            found[m.group_id].append({
                "id": _ref(s, m), "source": s.key, "source_name": s.name,
                "value": m.idp_group if s.kind == "sso" else m.ldap_group_dn,
            })
    return {
        "sources": [s.payload() for s in mine if s.configured],
        "groups": [{
            "id": r.group_id, "name": r.group.name,
            "kind": "site" if r.site_id else HEAD_OFFICE,
            "site": {"id": str(r.site_id), "name": r.site.name} if r.site_id else None,
            "mappings": found[r.group_id],
        } for r in rows],
    }


# ─── The setup's column ──────────────────────────────────────────────────────

def clean_setup(data, user, tenant, site_keys: set[str]) -> tuple[dict | None, list[str]]:
    """``{source, groups: {site id | "head_office": value}}`` from the setup
    request: the source and the values to map, or errors."""
    if data is None:
        return None, []
    if not isinstance(data, dict) or set(data) - {"source", "groups"}:
        return None, ["{source, groups}."]
    source = source_for(user, tenant, data.get("source"))
    if source is None:
        return None, ["Not a directory or SSO provider you may manage."]
    raw = data.get("groups", {})
    if not isinstance(raw, dict):
        return None, ["groups: an object of site id or head_office to a group."]
    values, errors = {}, []
    for key, value in raw.items():
        if key not in site_keys:
            errors.append(f"{key}: not a site or Head office of this request.")
            continue
        if isinstance(value, str) and not value.strip():
            continue
        clean, err = source.clean(value)
        if err:
            errors.append(f"{key}: {err}")
        else:
            values[key] = clean
    return {"source": source, "values": values}, errors


def plan_setup(want: dict | None, rows) -> list[dict | None]:
    """What each setup row's directory group does: ``create``, ``reuse`` (it is
    mapped to this group already) or ``taken`` (mapped to another group)."""
    if not want:
        return [None] * len(rows)
    source, out = want["source"], []
    for row in rows:
        value = want["values"].get(str(row.site.pk) if row.site else HEAD_OFFICE)
        if not value:
            out.append(None)
            continue
        m = source.find(value)
        if m is None:
            out.append({"value": value, "action": "create", "taken_by": None})
        elif row.group is not None and m.group_id == row.group.pk:
            out.append({"value": value, "action": "reuse", "taken_by": None})
        else:
            out.append({"value": value, "action": "taken", "taken_by": m.group.name})
    return out


def apply_setup(want: dict | None, rows, shown: list[dict | None]) -> None:
    """Map each row's directory group, once its group exists."""
    if not want:
        return
    source, errors = want["source"], []
    for row, d in zip(rows, shown, strict=True):
        if d is None:
            continue
        if d["action"] == "taken":
            errors.append(f"{d['value']} is mapped to {d['taken_by']}.")
        elif d["action"] == "create" and (why := source.why_not(row.group)):
            errors.append(why)
    if errors:
        raise Refused({"directory": errors})
    for row, d in zip(rows, shown, strict=True):
        if d is not None and d["action"] == "create":
            source.create(row.group, d["value"])


# ─── The Access tab's endpoint ───────────────────────────────────────────────

def _site(user, tenant, raw):
    import uuid

    from .site_access import _viewable_sites

    try:
        pk = uuid.UUID(str(raw))
    except ValueError:
        return None
    return _viewable_sites(user, tenant).filter(pk=pk).first()


@extend_schema(
    methods=["GET"],
    summary="Local IT: directory and SSO groups mapped to the site groups",
    tags=["rbac"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="`{sources: [{id, kind, name}], groups: [{id, name, kind, site, "
        "mappings: [{id, source, source_name, value}]}]}`. `?site=` limits groups to that "
        "site's group and Head office. Only sources the caller may manage on their own "
        "settings page; empty when none.",
    ),
)
@extend_schema(
    methods=["POST"],
    summary="Local IT: map a directory or SSO group to a site group",
    tags=["rbac"],
    request=OpenApiTypes.OBJECT,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="`{source, group_id, value}` → the mapping. 400 with field errors.",
    ),
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def site_access_directory(request):
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)
    if request.method == "GET":
        site = None
        if request.query_params.get("site"):
            site = _site(request.user, tenant, request.query_params["site"])
            if site is None:
                return Response({"detail": "Not found."}, status=404)
        return Response(_listing(request.user, tenant, site))

    data = request.data if isinstance(request.data, dict) else {}
    if not sources(request.user, tenant):
        return Response({"detail": "Managing directory groups takes admin rights."},
                        status=403)
    errors = {k: ["Unknown field."] for k in data if k not in ("source", "group_id", "value")}
    source = source_for(request.user, tenant, data.get("source"))
    if source is None:
        errors["source"] = ["Not a directory or SSO provider you may manage."]
    gid = data.get("group_id")
    row = site_groups(request.user, tenant).filter(group_id=gid).first() \
        if isinstance(gid, int) and not isinstance(gid, bool) else None
    if row is None:
        errors["group_id"] = ["Not a site group of this tenant."]
    value, err = source.clean(data.get("value")) if source else ("", None)
    if err:
        errors["value"] = [err]
    if errors:
        return Response(errors, status=400)
    taken = source.find(value)
    if taken is not None:
        return Response({"value": [f"Mapped to {taken.group.name} already."]}, status=400)
    why = source.why_not(row.group)
    if why:
        return Response({"group_id": [why]}, status=400)
    try:
        with transaction.atomic():
            m = source.create(row.group, value)
    except IntegrityError:
        return Response({"value": ["Mapped already."]}, status=400)
    return Response({"id": _ref(source, m), "source": source.key,
                     "source_name": source.name, "value": value, "group_id": row.group_id},
                    status=201)


@extend_schema(
    summary="Local IT: remove a directory or SSO group of a site group",
    tags=["rbac"],
    request=None,
    responses={204: None},
)
@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def site_access_directory_mapping(request, ref: str):
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)
    kind, _, pk = ref.partition(":")
    groups = site_groups(request.user, tenant).values("group_id")
    if pk.isdecimal() and kind in ("ldap", "sso"):
        for s in sources(request.user, tenant):
            if s.kind != kind:
                continue
            m = s.mappings().filter(pk=int(pk), group_id__in=groups,
                                    grants_superuser=False).first()
            if m is not None:
                m.delete()
                return Response(status=204)
    return Response({"detail": "Not found."}, status=404)
