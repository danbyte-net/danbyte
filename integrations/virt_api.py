"""Virtualization review inbox: pending changes from review/manual sources,
resolved by accept (apply) or ignore (dismiss)."""
from __future__ import annotations

from django.db.models import Exists, OuterRef
from rest_framework import serializers
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.models import VRF, Device, Location, Prefix, Site
from api.serializers import (
    StatusMiniSerializer,
    TenantScopedModelSerializer,
    TenantScopedPrimaryKeyRelatedField,
)
from api.viewsets import TenantScopedViewSet
from auth_api import rbac

from .azure_regions import region_name
from .models import VirtChange, VirtNetwork, VirtPlacementRule, VirtPrefixLink
from .toggles import IntegrationToggleMixin
from .virt_sync import PROVIDERS


def _status(obj, model):
    """``obj``'s status as ``StatusMini`` (id, name, slug, color,
    text_color) plus ``is_default``: whether it is the status a new
    ``model`` gets (its ``default_for``) - the diagrams pill only the
    others. None without a status."""
    if not obj.status_id:
        return None
    return {
        **StatusMiniSerializer(obj.status).data,
        "is_default": model in (obj.status.default_for or []),
    }


class VirtNetworkSerializer(serializers.ModelSerializer):
    """A synced hypervisor network (port-group / bridge) with the VLAN it maps
    to and the VMs currently attached - the switch→network→VM linkage that
    feeds the switch page and the virtual topology view."""

    vlan = serializers.SerializerMethodField()
    vms = serializers.SerializerMethodField()
    vswitch_name = serializers.CharField(
        source="vswitch.name", read_only=True, default=None
    )
    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    vrf = serializers.SerializerMethodField()
    prefixes = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    #: Azure: the name of the region whose code is in ``facts``.
    region_name = serializers.SerializerMethodField()

    def get_region_name(self, obj) -> str:
        return region_name((obj.facts or {}).get("region") or "")

    def get_vrf(self, obj):
        """The routing context in force, and whether it was set here.

        A network that states nothing inherits its switch's VRF, so showing the
        bare field would read as "Global" when it is really "follow the
        switch". ``inherited`` is what lets the editor say which.
        """
        if obj.vrf_id:
            return {"id": str(obj.vrf_id), "name": obj.vrf.name,
                    "inherited": False}
        sw = obj.vswitch
        if sw is not None and sw.vrf_id:
            return {"id": str(sw.vrf_id), "name": sw.vrf.name,
                    "inherited": True}
        return None

    class Meta:
        model = VirtNetwork
        fields = ["id", "name", "ext_key", "vlan", "vswitch", "vswitch_name",
                  "vrf", "vrf_id", "vms", "sdn_zone", "sdn_alias", "sdn_tag",
                  "facts", "region_name", "prefixes", "state", "last_seen_at"]
        # Everything else mirrors the hypervisor; the VRF is Danbyte's call.
        read_only_fields = [f for f in fields if f != "vrf_id"]

    def validate_vrf_id(self, value):
        # Its prefixes say where an Azure network is, so moving them moves it.
        if self.instance is not None and self.instance.source.kind == "azure":
            raise serializers.ValidationError(
                "Move the prefixes of this network to the other VRF instead.")
        return value

    def get_prefixes(self, obj) -> list[dict]:
        """The prefixes of an Azure network, those the reader may see."""
        request = self.context.get("request")
        if request is None or obj.source.kind != "azure":
            return []
        seen = self.context.setdefault("_visible_prefixes", {})
        if obj.source_id not in seen:
            seen[obj.source_id] = set(rbac.restrict_queryset(
                Prefix.objects.filter(
                    tenant=obj.source.tenant, virt_prefix_links__network__source=obj.source),
                request.user, obj.source.tenant, "prefix", "view").values_list("pk", flat=True))
        rows = {link.prefix_id: link.prefix for link in obj.prefix_links.all()
                if link.prefix_id in seen[obj.source_id]}
        return [{"id": str(p.pk), "cidr": str(p.cidr)} for p in sorted(
            rows.values(), key=lambda p: (":" in p.cidr, str(p.cidr)))]

    def get_state(self, obj) -> str:
        """Of an Azure network: ``here``, ``review``, ``ignored`` or ``gone``."""
        if obj.source.kind != "azure":
            return ""
        if obj.missing_since:
            return "gone"
        pending = [c for c in obj.changes.all() if c.kind in ("new_prefix", "match_prefix")]
        if any(not c.ignored for c in pending):
            return "review"
        if obj.prefix_links.all():
            return "here"
        return "ignored" if pending else "review"

    def get_vlan(self, obj):
        if not obj.vlan_id:
            return None
        # Rail colour: the VLAN's own colour first, its zone's second (zones
        # carry firewall semantics but their colour is still meaningful),
        # frontend palette fallback when neither is set. The status rides
        # along so the rail can wear it as a pill.
        vlan = obj.vlan
        zone = vlan.zone
        return {"id": str(obj.vlan_id), "vlan_id": vlan.vlan_id,
                "name": vlan.name,
                "color": vlan.color or (zone.color if zone else None),
                "status": _status(vlan, "vlan")}

    def _visible_vms(self, source):
        """The VMs of ``source``'s tenant this request may view, as a
        queryset - worked out once per response, not per network. None
        without a request (nothing to scope by): no VMs."""
        from api.models import VirtualMachine

        cache = self.context.setdefault("_visible_vms", {})
        if source.tenant_id not in cache:
            request = self.context.get("request")
            tenant = source.tenant
            cache[source.tenant_id] = (
                rbac.restrict_queryset(
                    VirtualMachine.objects.filter(tenant=tenant),
                    request.user, tenant, "virtualmachine", "view",
                ).values("pk")
                if request is not None
                else None
            )
        return cache[source.tenant_id]

    def get_vms(self, obj):
        from api.models import VMInterface

        # Only the VMs the caller may view: a network is listable with its
        # own grant, and a VM grant can be narrower (or site scoped).
        visible = self._visible_vms(obj.source)
        if visible is None:
            return []
        seen: dict = {}

        def _add(iface):
            vm = iface.vm
            if vm.id not in seen:
                role = vm.role if vm.role_id else None
                seen[vm.id] = {
                    "id": str(vm.id), "name": vm.name,
                    "status": vm.status.name if vm.status_id else None,
                    # The status with its color, and the role's, so the
                    # topology colors the VM's card from data.
                    "status_mini": _status(vm, "virtualmachine"),
                    "role": (
                        {"id": str(role.id), "name": role.name,
                         "color": role.color}
                        if role else None
                    ),
                    # Which VM interface rides this network - the topology
                    # labels the connector leg with it.
                    "iface": iface.name,
                }

        # The direct links the sync records are the truth - vCenter never
        # states a VLAN on the NIC, so link-less inference misses every
        # vCenter VM (#46).
        for link in obj.links.filter(
            vm_interface__vm__in=visible
        ).select_related(
            "vm_interface__vm", "vm_interface__vm__status",
            "vm_interface__vm__role",
        ):
            _add(link.vm_interface)
        # VLAN inference kept as a union: operator-modelled interfaces with a
        # matching VLAN but no sync link still belong on the rail.
        if obj.vlan_id:
            for i in (
                VMInterface.objects.filter(vlan_id=obj.vlan_id, vm__in=visible)
                .select_related("vm", "vm__status", "vm__role")
            ):
                _add(i)
        return list(seen.values())


class VirtNetworkViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Synced networks; filter by ``?vswitch=`` or ``?source=``.

    Read-only except for the **VRF**: everything else mirrors the hypervisor,
    but which routing context a network's addresses belong to is Danbyte's
    call, so PATCH is allowed for that one field.
    """
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"vm_id": "vm", "virtual_machine_id": "vm"}

    integration_keys = ("virtualization",)
    tenant_field = "source__tenant"
    http_method_names = ["get", "patch"]
    queryset = VirtNetwork.objects.select_related(
        "source", "vlan", "vlan__zone", "vlan__status", "vswitch", "vrf",
        "vswitch__vrf",
    ).prefetch_related("prefix_links__prefix", "changes").order_by("name", "ext_key")
    serializer_class = VirtNetworkSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        vs = self.request.query_params.get("vswitch")
        if vs:
            qs = qs.filter(vswitch_id=vs)
        src = self.request.query_params.get("source")
        if src:
            qs = qs.filter(source_id=src)
        vm = self.request.query_params.get("vm")
        if vm:
            # Networks this VM touches: the sync's direct links, plus VLAN
            # inference for operator-modelled interfaces.
            from django.db.models import Q

            qs = qs.filter(
                Q(links__vm_interface__vm_id=vm)
                | Q(vlan__isnull=False, vlan__vm_interfaces__vm_id=vm)
            ).distinct()
        return qs


class VirtChangeSerializer(serializers.ModelSerializer):
    kind_display = serializers.SerializerMethodField()
    detail = serializers.SerializerMethodField()
    source_name = serializers.CharField(source="source.name", read_only=True)
    #: Null on a hypervisor that keys guests by string - see guest_key.
    vmid = serializers.IntegerField(source="guest.vmid", read_only=True, default=None)
    #: Whichever identity this guest's hypervisor uses, as text.
    guest_key = serializers.SerializerMethodField()
    node = serializers.CharField(source="guest.node", read_only=True, default="")
    vm_name = serializers.SerializerMethodField()
    #: The devices a "Which device is it?" may mean, those the reader may see.
    candidates = serializers.SerializerMethodField()
    #: Azure: some of the network is in Danbyte already, so this adds to it.
    network_known = serializers.SerializerMethodField()

    def get_network_known(self, obj) -> bool:
        return getattr(obj, "network_known", False)

    def get_kind_display(self, obj) -> str:
        if obj.kind == "new_guest" and obj.source.kind in PROVIDERS:
            return "New VM"
        if obj.kind == "gone" and obj.source.kind == "azure":
            return "No longer in Azure"
        if obj.kind == "new_prefix" and obj.network_id:
            one = len((obj.detail or {}).get("prefixes") or ()) == 1
            if obj.network.ext_key == "public":
                return "New public address" if one else "New public addresses"
            if self.get_network_known(obj):
                return "New prefix" if one else "New prefixes"
        return obj.get_kind_display()

    def get_detail(self, obj) -> dict:
        # Its devices go out in ``candidates``, by what the reader may see.
        return {k: v for k, v in (obj.detail or {}).items() if k != "candidates"}

    def get_candidates(self, obj) -> list[dict]:
        ids = (obj.detail or {}).get("candidates")
        view = self.context.get("view")
        if not ids or view is None:
            return []
        return [{"id": str(pk), "name": name} for pk, name in view.visible_devices().filter(
            pk__in=ids).order_by("name").values_list("id", "name")]

    def get_guest_key(self, obj) -> str:
        return str(obj.guest.key() or "") if obj.guest_id else obj.network.ext_key

    def get_vm_name(self, obj):
        if obj.vm_id:
            return obj.vm.name
        if obj.device_id:
            return obj.device.name
        if obj.network_id:
            return obj.network.name
        return (obj.detail or {}).get("name", "")

    class Meta:
        model = VirtChange
        fields = ["id", "source", "source_name", "kind", "kind_display",
                  "vmid", "guest_key", "node", "vm", "device", "network", "network_known",
                  "vm_name", "detail", "candidates", "ignored", "last_seen_at"]
        read_only_fields = fields


class _DeviceChoice(serializers.Serializer):
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), required=False, allow_null=True)


class _VrfChoice(serializers.Serializer):
    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(), required=False, allow_null=True)
    own_vrf = serializers.BooleanField(required=False, default=False)


class VirtChangeViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Read + accept/ignore. Rows are only ever created by the sync engine."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"vm_id": "vm", "virtual_machine_id": "vm"}

    integration_keys = ("virtualization",)
    tenant_field = "source__tenant"
    http_method_names = ["get", "post"]
    queryset = VirtChange.objects.select_related(
        "source", "guest", "vm", "device", "network").annotate(
        network_known=Exists(VirtPrefixLink.objects.filter(network=OuterRef("network"))),
    ).order_by(
        "kind", "guest__vmid", "guest__ext_id"
    )
    serializer_class = VirtChangeSerializer
    rbac_action_map = {"accept": "change", "ignore": "change"}

    def create(self, request, *args, **kwargs):
        from rest_framework.exceptions import MethodNotAllowed

        raise MethodNotAllowed("POST")

    def get_queryset(self):
        qs = super().get_queryset()
        source = self.request.query_params.get("source")
        if source:
            qs = qs.filter(source_id=source)
        vm = self.request.query_params.get("vm")
        if vm:
            qs = qs.filter(vm_id=vm)
        if self.request.query_params.get("ignored") != "1":
            qs = qs.filter(ignored=False)
        return qs

    def visible_devices(self):
        tenant = self._tenant_or_403()
        return rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant), self.request.user, tenant, "device", "view")

    def _accept_datalix(self, request, change):
        """Accept with the caller's own rights on what it writes. ``device_id``
        names the device a dedicated server is; null adds a new one."""
        from . import datalix_sync

        device = None
        if change.kind in ("new_device", "match_device"):
            if change.kind == "match_device" and "device_id" not in request.data:
                raise serializers.ValidationError(
                    {"device_id": "Choose the device, or add the server as a new one."})
            ser = _DeviceChoice(data=request.data, context={"request": request})
            ser.is_valid(raise_exception=True)
            device = ser.validated_data.get("device")
            if device is not None and not self.visible_devices().filter(pk=device.pk).exists():
                raise serializers.ValidationError({"device_id": "Unknown device."})
        try:
            notes = datalix_sync.accept(
                change.pk, tenant=self._tenant_or_403(), user=request.user, device=device)
        except datalix_sync.Gone as exc:
            return Response({"detail": str(exc)}, status=404)
        except datalix_sync.Refused as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({"ok": True, "notes": notes})

    def _accept_azure(self, request, change):
        """As for Datalix. For a virtual network, ``vrf_id`` names the VRF it
        goes in, where null is Global, and ``own_vrf`` makes a new one."""
        from . import azure_sync

        choice = None
        if change.network_id and ("vrf_id" in request.data or "own_vrf" in request.data):
            ser = _VrfChoice(data=request.data, context={"request": request})
            ser.is_valid(raise_exception=True)
            vrf, tenant = ser.validated_data.get("vrf"), self._tenant_or_403()
            if vrf is not None and not rbac.restrict_queryset(
                    VRF.objects.filter(tenant=tenant), request.user, tenant, "vrf", "view",
            ).filter(pk=vrf.pk).exists():
                raise serializers.ValidationError({"vrf_id": "Unknown VRF."})
            choice = ("own", None) if ser.validated_data["own_vrf"] else ("vrf", vrf)
        try:
            notes = azure_sync.accept(
                change.pk, tenant=self._tenant_or_403(), user=request.user, choice=choice)
        except azure_sync.Gone as exc:
            return Response({"detail": str(exc)}, status=404)
        except azure_sync.Refused as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({"ok": True, "notes": notes})

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        """Apply this change to the inventory."""
        from .virt_sync import apply_change

        change = self.get_object()
        if change.source.kind == "datalix":
            return self._accept_datalix(request, change)
        if change.source.kind == "azure":
            return self._accept_azure(request, change)
        apply_change(change)
        return Response({"ok": True})

    @action(detail=True, methods=["post"])
    def ignore(self, request, pk=None):
        """Dismiss this change until it changes again."""
        from .virt_sync import ignore_change

        change = self.get_object()
        ignore_change(change)
        return Response({"ok": True})


class VirtPlacementRuleSerializer(TenantScopedModelSerializer):
    """A rule mapping the hypervisor's own structure to a Site."""

    scope_display = serializers.CharField(
        source="get_scope_display", read_only=True
    )
    site = serializers.SerializerMethodField()
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True
    )
    location = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    def get_site(self, obj):
        return {"id": str(obj.site_id), "name": obj.site.name}

    def get_location(self, obj):
        if not obj.location_id:
            return None
        return {"id": str(obj.location_id), "name": obj.location.name}

    def validate(self, attrs):
        # The source is a plain FK in the payload, so it must be checked
        # against the active tenant - a posted id is never trusted.
        src = attrs.get("source") or getattr(self.instance, "source", None)
        request = self.context.get("request") if self.context else None
        if src is not None and request is not None:
            from api.views import _get_active_tenant

            tenant = _get_active_tenant(request)
            if tenant is not None and src.tenant_id != tenant.id:
                raise serializers.ValidationError(
                    {"source": "Unknown virtualization source."}
                )
        # A Location outside the rule's Site would place a device somewhere it
        # physically isn't; refuse it here rather than silently dropping it.
        site = attrs.get("site") or getattr(self.instance, "site", None)
        loc = attrs.get("location", getattr(self.instance, "location", None))
        if loc is not None and site is not None and loc.site_id != site.id:
            raise serializers.ValidationError(
                {"location_id": f"«{loc.name}» is not in site «{site.name}»."}
            )
        return attrs

    class Meta:
        model = VirtPlacementRule
        fields = ["id", "source", "scope", "scope_display", "pattern",
                  "site", "site_id", "location", "location_id", "weight",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "scope_display", "created_at", "updated_at"]


class VirtPlacementRuleViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Placement rules for a source; filter with ``?source=``."""

    integration_keys = ("virtualization",)
    tenant_field = "source__tenant"
    queryset = VirtPlacementRule.objects.select_related(
        "site", "location", "source"
    ).order_by("scope", "weight", "pattern")
    serializer_class = VirtPlacementRuleSerializer

    def perform_create(self, serializer):
        # Tenant is implied by the source, so there is nothing to stamp -
        # the base class would try to pass the `source__tenant` traversal as a
        # model kwarg and blow up. `source` is validated below instead.
        serializer.save()

    def get_queryset(self):
        qs = super().get_queryset()
        src = self.request.query_params.get("source") if self.request else None
        return qs.filter(source_id=src) if src else qs


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def provider_facts(request):
    """What the provider's own page says about a rented server:
    ``?virtual_machine=<id>`` or ``?device=<id>``. For whoever may see that
    record; empty for one that no provider rents out."""
    import uuid

    from api.models import VirtualMachine
    from api.views import _get_active_tenant

    from .models import VirtGuest
    from .toggles import integration_enabled

    tenant = _get_active_tenant(request)
    for key, model, field in (("virtual_machine", VirtualMachine, "vm"),
                              ("device", Device, "device")):
        try:
            pk = uuid.UUID(request.query_params.get(key, ""))
        except ValueError:
            continue
        kinds = [k for k in PROVIDERS if integration_enabled(tenant, f"virt_{k}")]
        if not kinds:
            break
        seen = rbac.restrict_queryset(
            model.objects.filter(tenant=tenant), request.user, tenant,
            model._meta.model_name, "view").filter(pk=pk)
        guest = VirtGuest.objects.filter(
            source__tenant=tenant, source__kind__in=kinds, **{f"{field}__in": seen},
        ).select_related("source").first()
        if guest is not None and guest.facts:
            facts = dict(guest.facts)
            if facts.get("region"):  # Azure's code for it
                facts["region_name"] = region_name(facts["region"])
            return Response({
                "source": {"id": str(guest.source_id), "name": guest.source.name,
                           "kind": guest.source.kind},
                "service": guest.ext_id, "read_at": guest.last_seen_at, "facts": facts})
        break
    return Response({"source": None, "service": "", "read_at": None, "facts": {}})
