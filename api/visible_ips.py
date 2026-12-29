"""The IP addresses a caller may see where another row lists them.

An interface's address list, a VM interface's, and a tunnel end's outside
address are IP rows in their own right. They pass the caller's
``ipaddress.view`` scope in the active tenant, the same rule as the IP list
and the interface IPs tab, so a viewer limited to Site A never learns the
Site B address bound to a Site A port. A device's primary, secondary and OOB
addresses are device attributes and are not filtered here (see
``topology_enrich._card_ips``).

Viewsets prefetch the visible rows once per page with the ``*_prefetch``
helpers; serializers read them through ``assigned_ips`` / ``outside_ip``,
which fall back to one restricted query for a row that was not prefetched
(a create's response).
"""
from __future__ import annotations

from django.db.models import Prefetch

# Where the prefetched, already-restricted rows land on each parent row.
VISIBLE_IPS = "visible_ips"
VISIBLE_OUTSIDE_IP = "visible_outside_ip"


def visible_ips(request, tenant):
    """The tenant's IP rows the caller may view, unevaluated.

    A superuser gets the tenant's rows unchanged. No grant, no tenant or no
    signed-in user gives ``none()``, which Django answers without a query.
    """
    from auth_api import rbac

    from .models import IPAddress

    qs = IPAddress.objects.filter(tenant=tenant)
    user = getattr(request, "user", None)
    if tenant is None or not getattr(user, "is_authenticated", False):
        return qs.none()
    return rbac.restrict_queryset(qs, user, tenant, "ipaddress", "view")


def assigned_ips_prefetch(request, tenant, fk="assigned_interface"):
    """``ip_addresses`` of each interface (``fk="assigned_vm_interface"`` for
    VM interfaces), cut to the visible rows: one query per page."""
    return Prefetch(
        "ip_addresses",
        queryset=visible_ips(request, tenant).only("id", "ip_address", fk),
        to_attr=VISIBLE_IPS,
    )


def outside_ip_prefetch(request, tenant, lookup="outside_ip"):
    """Each tunnel end's ``outside_ip`` when the caller may view it, else
    None: one query per page. From a tunnel, ``lookup`` is
    ``terminations__outside_ip``."""
    return Prefetch(
        lookup,
        queryset=visible_ips(request, tenant).only("id", "ip_address"),
        to_attr=VISIBLE_OUTSIDE_IP,
    )


def forget_visible(obj) -> None:
    """Drop the visible rows prefetched onto ``obj`` before a write.

    DRF clears ``_prefetched_objects_cache`` after an update but not a
    ``to_attr`` list, so the response would repeat the pre-save addresses.
    With them gone the serializer's restricted fallback reads the saved row.
    """
    obj.__dict__.pop(VISIBLE_IPS, None)
    obj.__dict__.pop(VISIBLE_OUTSIDE_IP, None)


def _active_tenant(context, tenant_id):
    """The request and its active tenant when that tenant owns the row, else
    ``(None, None)`` - a row from another tenant lists nothing."""
    request = context.get("request")
    if request is None:
        return None, None
    from .views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None or tenant.id != tenant_id:
        return None, None
    return request, tenant


def assigned_ips(obj, context, fk, tenant_id) -> list:
    """The IPs assigned to ``obj`` through ``fk`` that the caller may view."""
    ips = getattr(obj, VISIBLE_IPS, None)
    if ips is not None:
        return ips
    request, tenant = _active_tenant(context, tenant_id)
    if tenant is None or obj.pk is None:
        return []
    return list(
        visible_ips(request, tenant).filter(**{fk: obj}).only("id", "ip_address")
    )


def visible_children(data, context, slug, tenant_path) -> list:
    """The rows of a nested child list (a circuit's, tunnel's or L2VPN's
    terminations) that the caller may view as ``slug`` (#426).

    The parent can be tenant-wide while each child belongs to a site, so a
    viewer limited to Site A must not read Site B's end through the parent.
    The visible ids are worked out once per request and type, then the
    already-loaded rows are cut in Python, so a prefetched page stays one
    query. No request or tenant lists nothing.
    """
    rows = list(data.all()) if hasattr(data, "all") else list(data)
    request = context.get("request")
    user = getattr(request, "user", None)
    if request is None or not getattr(user, "is_authenticated", False):
        return []
    from auth_api import rbac

    from .views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        return []
    holder = getattr(request, "_request", request)
    memo = holder.__dict__.setdefault("_danbyte_visible_children", {})
    key = (slug, tenant.id)
    if key not in memo:
        rule = rbac.row_filter(user, tenant, slug, "view")
        if rule is True or rule is None:
            memo[key] = rule
        else:
            from auth_api.object_types import model_for

            memo[key] = frozenset(
                model_for(slug)._default_manager
                .filter(**{tenant_path: tenant}).filter(rule)
                .values_list("pk", flat=True)
            )
    allowed = memo[key]
    if allowed is True:
        return rows
    if allowed is None:
        return []
    return [row for row in rows if row.pk in allowed]


def hidden_children(data, context, slug, tenant_path) -> list:
    """The rows :func:`visible_children` leaves out. A form that sets such a
    list as a whole sends back only the rows it was shown, so a save keeps
    these (#637). Without a request there is no caller to hide them from."""
    rows = list(data.all()) if hasattr(data, "all") else list(data)
    if not rows or context.get("request") is None:
        return []
    seen = {row.pk for row in visible_children(rows, context, slug, tenant_path)}
    return [row for row in rows if row.pk not in seen]


def keep_hidden(instance, validated_data, context, fields: dict) -> None:
    """Add to each many-to-many list in ``validated_data`` the rows of
    ``instance`` its writer can't see. ``fields``: ``{source: (slug,
    tenant_path)}``."""
    for name, (slug, tenant_path) in fields.items():
        if name in validated_data:
            hidden = hidden_children(getattr(instance, name), context, slug, tenant_path)
            if hidden:
                sent = {row.pk for row in validated_data[name]}
                validated_data[name] = [
                    *validated_data[name], *(r for r in hidden if r.pk not in sent)]


def visible_devices(request):
    """The active tenant's devices the caller may view, unevaluated."""
    from auth_api import rbac

    from .models import Device
    from .views import _get_active_tenant

    tenant = _get_active_tenant(request)
    return rbac.restrict_queryset(
        Device.objects.filter(tenant=tenant), request.user, tenant, "device", "view")


def may_name(row, context, slug) -> bool:
    """Whether a response may name ``row`` (with a ``tenant`` of its own) to
    its caller. Without a request there is no caller to hide it from."""
    if row is None:
        return False
    return context.get("request") is None or bool(
        visible_children([row], context, slug, "tenant"))


def named(row, context, slug, fallback: str) -> str:
    """``row``'s name for a message, or ``fallback`` when the caller may not
    view it."""
    return row.name if may_name(row, context, slug) else fallback


def outside_ip(obj, context, tenant_id):
    """A tunnel end's outside address when the caller may view it."""
    if obj.outside_ip_id is None:
        return None
    if hasattr(obj, VISIBLE_OUTSIDE_IP):
        return getattr(obj, VISIBLE_OUTSIDE_IP)
    request, tenant = _active_tenant(context, tenant_id)
    if tenant is None:
        return None
    return (
        visible_ips(request, tenant)
        .filter(pk=obj.outside_ip_id)
        .only("id", "ip_address")
        .first()
    )
