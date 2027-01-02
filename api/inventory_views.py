"""Ansible dynamic-inventory endpoint - Danbyte as a pull source of truth.

`GET /api/inventory/ansible/` returns the standard Ansible inventory-script JSON
for the active tenant's **devices and virtual machines**: groups by
site/region/role/platform/status/tag (plus cluster/cluster-group for VMs), and
per-host vars (primary IP as ansible_host, key attributes, and the merged config
context). Point an Ansible inventory plugin / `-i` script at it and playbooks
render + push - credentials stay in the runner, never in Danbyte.

Each host's ``danbyte.kind`` is ``device`` or ``virtual_machine``, and the
``all_devices`` / ``all_vms`` groups let a play target one or the other. Each
host lists its application groups and installed applications (#436), and
every assigned group is an ``app_group_<slug>`` inventory group. Host
names are expected unique across devices and VMs (Ansible requires it); on the
rare collision the device wins and the VM is skipped.
"""
from __future__ import annotations

import re

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
)
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auth_api.rbac import restrict_queryset
from auth_api.people_scope import current as people_now
from core.tags import TAGS, tags_of

from .config_context import ContextSet, render_config_context
from .natural import natural
from .views import _get_active_tenant

#: How many hosts of an inventory are read together.
HOSTS_AT_ONCE = 1000


def _grp(*parts) -> str:
    """A safe Ansible group name (lowercase, non-alnum → _)."""
    raw = "_".join(str(p) for p in parts if p)
    return re.sub(r"[^a-z0-9_]+", "_", raw.lower()).strip("_") or "ungrouped"


def _interfaces(model, hosts) -> dict:
    """``{host id: [its interfaces as a playbook reads them, in order]}``, for
    Interface or VMInterface. Read as plain values: a fleet has a hundred
    thousand of them, and an object for each took most of the time (#641).

    An address has its CIDR too (its own mask length, else the prefix's), so a
    play can render either form."""
    from django.contrib.contenttypes.models import ContentType

    from core.models import TaggedItem

    from .models import Interface, IPAddress

    device = model is Interface
    parent = "device_id" if device else "vm_id"
    link = "assigned_interface" if device else "assigned_vm_interface"
    mine = {f"{parent}__in": [h.pk for h in hosts]}

    addresses: dict = {}
    for owner, address, length, cidr in IPAddress.objects.filter(
        **{f"{link}__{k}": v for k, v in mine.items()}
    ).order_by("ip_address").values_list(
            f"{link}_id", "ip_address", "mask_length", "prefix__cidr"):
        if length is None and cidr is not None:
            length = str(cidr).split("/")[-1]
        addresses.setdefault(owner, []).append({
            "address": address, "cidr": None if length is None else f"{address}/{length}"})

    tags: dict = {}
    for owner, slug in TaggedItem.objects.filter(
        content_type=ContentType.objects.get_for_model(model),
        object_id__in=model.objects.filter(**mine).order_by().values("pk"),
    ).order_by("tag__name").values_list("object_id", "tag__slug"):
        tags.setdefault(owner, []).append(slug)

    people = people_now()
    out: dict = {h.pk: [] for h in hosts}
    fields = [parent, "pk", "name", "enabled", "mac_address", "mtu", "speed",
              "vlan__vlan_id", "vlan__name", "custom_fields"]
    if device:  # a VM's interface is virtual by definition
        fields += ["type", "virtual"]
    for host, pk, name, enabled, mac, mtu, speed, vid, vlan, custom, *more in (
            model.objects.filter(**mine).order_by(natural("name")).values_list(*fields)):
        out[host].append({
            "name": name,
            **({"type": more[0] or None} if device else {}),
            "enabled": enabled,
            "mac_address": mac or None,
            "mtu": mtu,
            "speed": speed or None,
            **({"virtual": more[1]} if device else {}),
            "vlan": None if vid is None else {"vid": vid, "name": vlan},
            "ip_addresses": addresses.get(pk, []),
            "tags": tags.get(pk, []),
            "custom_fields": people.custom_fields(custom or {}),
        })
    return out


def _in_groups(hosts, model):
    """``(host, its interfaces)`` of a queryset, read a thousand hosts at a
    time and not kept."""
    batch = []
    for host in hosts.iterator(chunk_size=HOSTS_AT_ONCE):
        batch.append(host)
        if len(batch) == HOSTS_AT_ONCE:
            interfaces = _interfaces(model, batch)
            yield from ((h, interfaces[h.pk]) for h in batch)
            batch = []
    if batch:
        interfaces = _interfaces(model, batch)
        yield from ((h, interfaces[h.pk]) for h in batch)


def _software_prefetches() -> list:
    """The installs and application-group assignments a host's vars list
    (#436), joined once for the whole fleet."""
    from django.db.models import Prefetch

    from .models import ApplicationGroupAssignment, InstalledSoftware

    return [
        Prefetch(
            "installed_software", to_attr="read_software",
            queryset=InstalledSoftware.objects.select_related("application", "group")
            .order_by(natural("application__name"), "version"),
        ),
        Prefetch(
            "application_group_assignments", to_attr="read_application_groups",
            queryset=ApplicationGroupAssignment.objects.select_related("group")
            .order_by("group__slug"),
        ),
    ]


def _with_software(host):
    """``host`` with the lists of :func:`_software_prefetches`."""
    from django.db.models import prefetch_related_objects

    if "read_software" not in host.__dict__:
        prefetch_related_objects([host], *_software_prefetches())
    return host


def _software_vars(host) -> dict:
    """``application_groups`` (slugs) and ``applications`` - what a runner
    reads to set the host up."""
    _with_software(host)
    return {
        "application_groups": [a.group.slug for a in host.read_application_groups],
        "applications": [
            {
                "name": i.application.name,
                "slug": i.application.slug,
                "version": i.version or None,
                "group": i.group.slug if i.group_id else None,
            }
            for i in host.read_software
        ],
    }


def _software_groups(host) -> list[str]:
    return [_grp("app_group", a.group.slug)
            for a in _with_software(host).read_application_groups]


def with_inventory_relations(qs):
    """What ``device_hostvars`` and ``device_groups`` read of a device besides
    its interfaces, so that building them asks nothing more. A site, role or
    type that many devices share is read once, not once for each."""
    return qs.select_related("primary_ip").prefetch_related(
        "site__region", "role", "platform", "status", "device_type__manufacturer",
        TAGS, *_software_prefetches())


def device_hostvars(d, *, providers: bool = True, contexts: ContextSet | None = None,
                    interfaces: list | None = None) -> dict:
    """The per-host vars Ansible sees for one device - the ``danbyte`` metadata
    block, interfaces, custom fields, merged config context, and ansible_host.
    ``providers`` adds every registered render-context provider's block
    (``danbyte.routing``) - on by default for a single host, opt-in
    (``?routing=1``) on the fleet export, where most plays never read it.
    ``contexts`` and ``interfaces``: the tenant's config contexts and this
    device's part of :func:`_interfaces`, when many hosts were read together."""
    if interfaces is None:
        from .models import Interface

        interfaces = _interfaces(Interface, [d])[d.pk]
    hv = {
        "danbyte": {
            "id": str(d.id),
            "kind": "device",
            "site": d.site.name if d.site_id else None,
            "region": d.site.region.name if (d.site_id and d.site.region_id) else None,
            "role": d.role.slug if d.role_id else None,
            "platform": d.platform.slug if d.platform_id else None,
            "status": d.status.slug if d.status_id else None,
            "serial_number": d.serial_number or None,
            "asset_tag": d.asset_tag or None,
            "device_type": d.device_type.model if d.device_type_id else None,
            "manufacturer": (
                d.device_type.manufacturer.name
                if d.device_type_id and d.device_type.manufacturer_id else None
            ),
            "tags": [t.slug for t in tags_of(d)],
            # User-defined custom fields, keyed by field name. A playbook can
            # read e.g. ``danbyte.custom_fields.install_btop`` to gate a task.
            "custom_fields": people_now().custom_fields(d.custom_fields or {}),
            # The device's interfaces (name/type/mtu/mac/vlan/assigned IPs),
            # so network plays can iterate ``danbyte.interfaces``.
            "interfaces": interfaces,
            **_software_vars(d),
        },
        "config_context": render_config_context(d, contexts)["rendered"],
    }
    if providers:
        from .export_templates import provider_context

        hv["danbyte"].update(provider_context(d))
    if d.primary_ip_id:
        hv["ansible_host"] = d.primary_ip.ip_address
    return hv


def device_groups(d) -> list[str]:
    """The inventory groups one device belongs to (site/region/role/platform/
    status/tag/cf), plus the catch-all ``all_devices``."""
    groups = ["all_devices"]
    if d.site_id:
        groups.append(_grp("site", d.site.name))
        if d.site.region_id:
            groups.append(_grp("region", d.site.region.name))
    if d.role_id:
        groups.append(_grp("role", d.role.slug))
    if d.platform_id:
        groups.append(_grp("platform", d.platform.slug))
    groups.append(_grp("status", d.status.slug if d.status_id else "none"))
    for t in tags_of(d):
        groups.append(_grp("tag", t.slug))
    # Each boolean custom field that's ON becomes a ``cf_<name>`` group, so a
    # playbook can target ``hosts: cf_install_btop`` instead of a ``when:``.
    for key, val in (d.custom_fields or {}).items():
        if val is True:
            groups.append(_grp("cf", key))
    groups.extend(_software_groups(d))
    return groups


def with_vm_inventory_relations(qs):
    """:func:`with_inventory_relations` for what the VM functions read."""
    return qs.select_related("primary_ip").prefetch_related(
        "site__region", "role", "platform", "status", "cluster__group", "device",
        TAGS, *_software_prefetches())


def vm_hostvars(vm, *, contexts: ContextSet | None = None,
                interfaces: list | None = None) -> dict:
    """Per-host vars for one VM - the ``danbyte`` block (with cluster + resource
    facts), interfaces, custom fields, merged config context, and ansible_host."""
    if interfaces is None:
        from .models import VMInterface

        interfaces = _interfaces(VMInterface, [vm])[vm.pk]
    hv = {
        "danbyte": {
            "id": str(vm.id),
            "kind": "virtual_machine",
            "site": vm.site.name if vm.site_id else None,
            "region": vm.site.region.name if (vm.site_id and vm.site.region_id) else None,
            "role": vm.role.slug if vm.role_id else None,
            "platform": vm.platform.slug if vm.platform_id else None,
            "status": vm.status.slug if vm.status_id else None,
            "cluster": vm.cluster.name if vm.cluster_id else None,
            "cluster_group": (
                vm.cluster.group.name
                if vm.cluster_id and vm.cluster.group_id else None
            ),
            # The physical host the VM is pinned to, when one is set.
            "host": vm.device.name if vm.device_id else None,
            "vcpus": vm.vcpus,
            "memory_mb": vm.memory_mb,
            "disk_gb": vm.disk_gb,
            "tags": [t.slug for t in tags_of(vm)],
            "custom_fields": people_now().custom_fields(vm.custom_fields or {}),
            "interfaces": interfaces,
            **_software_vars(vm),
        },
        "config_context": render_config_context(vm, contexts)["rendered"],
    }
    if vm.primary_ip_id:
        hv["ansible_host"] = vm.primary_ip.ip_address
    return hv


def vm_groups(vm) -> list[str]:
    """The inventory groups one VM belongs to - the device set plus cluster and
    cluster-group, and the catch-all ``all_vms``."""
    groups = ["all_vms"]
    if vm.site_id:
        groups.append(_grp("site", vm.site.name))
        if vm.site.region_id:
            groups.append(_grp("region", vm.site.region.name))
    if vm.role_id:
        groups.append(_grp("role", vm.role.slug))
    if vm.platform_id:
        groups.append(_grp("platform", vm.platform.slug))
    if vm.cluster_id:
        groups.append(_grp("cluster", vm.cluster.name))
        if vm.cluster.group_id:
            groups.append(_grp("cluster_group", vm.cluster.group.name))
    groups.append(_grp("status", vm.status.slug if vm.status_id else "none"))
    for t in tags_of(vm):
        groups.append(_grp("tag", t.slug))
    for key, val in (vm.custom_fields or {}).items():
        if val is True:
            groups.append(_grp("cf", key))
    groups.extend(_software_groups(vm))
    return groups


@extend_schema(
    summary="Ansible dynamic-inventory JSON for the active tenant's devices + VMs",
    tags=["inventory"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="has_primary_ip",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Only devices with a primary IP (1/true/yes).",
        ),
        OpenApiParameter(
            name="status",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter by device status slug.",
        ),
        OpenApiParameter(
            name="site",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter by site name.",
        ),
        OpenApiParameter(
            name="role",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter by device role slug.",
        ),
        OpenApiParameter(
            name="platform",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter by platform slug.",
        ),
        OpenApiParameter(
            name="kind",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Limit to one kind: 'device' or 'vm'. Default: both.",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "Standard Ansible inventory-script JSON: `_meta.hostvars` per device "
            "and VM (danbyte metadata incl. `kind`, interfaces, custom fields, "
            "`application_groups` and `applications`, "
            "merged config context, ansible_host) plus site/region/role/platform/"
            "status/tag groups, `app_group_<slug>` groups, cluster/cluster-group for VMs, "
            "and all_devices/"
            "all_vms."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def ansible_inventory(request):
    tenant = _get_active_tenant(request)
    empty = {"_meta": {"hostvars": {}}, "all": {"children": ["ungrouped"]},
             "ungrouped": {"hosts": []}}
    if tenant is None:
        return Response(empty)

    from .models import Device, Interface

    qs = with_inventory_relations(
        Device.objects.filter(tenant=tenant)
    ).order_by(natural("name"))
    qs = restrict_queryset(qs, request.user, tenant, "device", "view")

    p = request.query_params
    if p.get("has_primary_ip") in ("1", "true", "yes"):
        qs = qs.exclude(primary_ip__isnull=True)
    if p.get("status"):
        qs = qs.filter(status__slug=p["status"])
    if p.get("site"):
        qs = qs.filter(site__name=p["site"])
    if p.get("role"):
        qs = qs.filter(role__slug=p["role"])
    if p.get("platform"):
        qs = qs.filter(platform__slug=p["platform"])

    hostvars: dict = {}
    groups: dict[str, set] = {}
    contexts = ContextSet(tenant.pk)

    def add(group: str, host: str):
        groups.setdefault(group, set()).add(host)

    kind = (p.get("kind") or "").lower()
    providers = p.get("routing") in ("1", "true", "yes")
    if kind != "vm":
        for d, interfaces in _in_groups(qs, Interface):
            host = d.name
            hostvars[host] = device_hostvars(
                d, providers=providers, contexts=contexts, interfaces=interfaces)
            for g in device_groups(d):
                add(g, host)

    if kind != "device":
        from .models import VirtualMachine, VMInterface

        vqs = with_vm_inventory_relations(
            VirtualMachine.objects.filter(tenant=tenant)
        ).order_by(natural("name"))
        vqs = restrict_queryset(vqs, request.user, tenant, "virtualmachine", "view")
        if p.get("has_primary_ip") in ("1", "true", "yes"):
            vqs = vqs.exclude(primary_ip__isnull=True)
        if p.get("status"):
            vqs = vqs.filter(status__slug=p["status"])
        if p.get("site"):
            vqs = vqs.filter(site__name=p["site"])
        if p.get("role"):
            vqs = vqs.filter(role__slug=p["role"])
        if p.get("platform"):
            vqs = vqs.filter(platform__slug=p["platform"])

        for vm, interfaces in _in_groups(vqs, VMInterface):
            host = vm.name
            # A device with the same name already claimed this host - Ansible
            # keys hostvars by name, so the device wins and the VM is skipped
            # rather than silently clobbering the device's vars.
            if host in hostvars:
                continue
            hostvars[host] = vm_hostvars(vm, contexts=contexts, interfaces=interfaces)
            for g in vm_groups(vm):
                add(g, host)

    out: dict = {"_meta": {"hostvars": hostvars}}
    for g, hosts in groups.items():
        out[g] = {"hosts": sorted(hosts)}
    out["all"] = {"children": sorted(groups.keys()) or ["ungrouped"]}
    if "ungrouped" not in out:
        out["ungrouped"] = {"hosts": []}
    return Response(out)
