"""``/api/devices/<id>/addresses/`` and ``/api/virtual-machines/<id>/addresses/``:
where a machine can be reached, the outside addresses of 1:1 NAT rules included.

A read of its own and not a field: the lists don't pay for it."""
from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import action
from rest_framework.response import Response


class AddressActionsMixin:
    """The machine is the caller's to view (the viewset's ``get_object``); the
    NAT rules and their addresses are asked of the caller's rights each."""

    @extend_schema(
        responses={200: OpenApiTypes.OBJECT}, summary="Where a device or VM can be reached")
    @action(detail=True, methods=["get"], url_path="addresses")
    def addresses(self, request, pk=None):
        """``addresses``: what Connect can choose from, its default first. Each
        has a ``kind`` (``primary``, ``oob``, ``nat``), the ``id`` of the IP
        address, ``address``, ``public`` and, for ``nat``, the ``rule_id``.
        ``nat_rules``: the static 1:1 NAT rules in force that lead here. Only
        what the caller may view."""
        from monitoring import connect_addresses

        from .models import Device
        from .serializers import NATRuleSerializer
        from .views import _get_active_tenant

        host, tenant = self.get_object(), _get_active_tenant(request)
        kind = "device" if isinstance(host, Device) else "virtualmachine"
        rules = connect_addresses.nat_rules(request.user, tenant, kind, host)
        return Response({
            "addresses": [a.as_dict() for a in connect_addresses.addresses(
                request.user, tenant, kind, host, rules)],
            "nat_rules": NATRuleSerializer(
                rules, many=True, context=self.get_serializer_context()).data})
