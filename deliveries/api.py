"""Deliveries API - mounted under ``/api/deliveries/`` (docs/features/deliveries.md#api).

* ``GET    /api/deliveries/`` - the list; ``?state=``, ``?open=true``,
  ``?site=``, ``?device=``, ``?part=``, ``?search=``.
* ``GET    /api/deliveries/<id>/`` - one, with its rows.
* ``PATCH  /api/deliveries/<id>/`` - date, carrier, tracking, note,
  responsible person; while being prepared, its rows.
* ``GET    /api/deliveries/<id>/activity/`` - what happened to it, latest first.
* ``DELETE /api/deliveries/<id>/`` - one being prepared, or closed.
* ``POST   /api/deliveries/send/`` - start one and send it (``prepare`` saves
  it unsent; ``dry_run`` answers what would happen).
* ``POST   /api/deliveries/<id>/send/`` - send one being prepared.
* ``POST   /api/deliveries/<id>/cancel/`` - the sender takes it back.
* ``POST   /api/deliveries/<id>/decline/`` - the destination sends it back.
* ``POST   /api/deliveries/<id>/confirm/`` - the destination confirms rows.
* ``GET    /api/deliveries/destinations/`` - the sites one may send to: names.
* ``GET    /api/deliveries/card/`` and ``POST .../card/close/`` - the corner card.
* ``GET|PUT /api/deliveries/contacts/<site id>/`` - who a site tells.
"""
from __future__ import annotations

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework import status as http
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from api.models import Device, InventoryItem, Site
from api.views import _get_active_tenant
from api.viewsets import TenantScopedViewSet
from auth_api import rbac
from auth_api.people_scope import current as people_now

from . import access, activity, services
from .models import Delivery, DeliveryItem, DeliveryNotice


def _person(u) -> dict | None:
    return people_now().person(u)


def _site(site, name) -> dict | None:
    if site is not None:
        return {"id": str(site.pk), "name": site.name}
    return {"id": None, "name": name} if name else None


class DeliverySerializer(serializers.ModelSerializer):
    display = serializers.SerializerMethodField()
    state_label = serializers.CharField(source="get_state_display", read_only=True)
    destination = serializers.SerializerMethodField()
    origin = serializers.SerializerMethodField()
    from_name = serializers.CharField(read_only=True)
    to_name = serializers.CharField(read_only=True)
    responsible = serializers.SerializerMethodField()
    sent_by = serializers.SerializerMethodField()
    closed_by = serializers.SerializerMethodField()
    arrival = serializers.SerializerMethodField()
    counts = serializers.SerializerMethodField()
    can = serializers.SerializerMethodField()
    #: In the list only: the last thing somebody did to it.
    last_activity = serializers.SerializerMethodField()

    class Meta:
        model = Delivery
        fields = [
            "id", "numid", "display", "state", "state_label", "destination", "origin",
            "supplier", "from_name", "to_name", "responsible", "carrier", "tracking",
            "expected_on", "note", "sent_by", "sent_at", "closed_by", "closed_at",
            "declined", "reason", "arrival", "counts", "can", "last_activity",
            "created_at", "updated_at",
        ]
        read_only_fields = fields

    def get_display(self, obj) -> str:
        return str(obj)

    def get_destination(self, obj) -> dict | None:
        return _site(obj.destination, obj.destination_name)

    def get_origin(self, obj) -> dict | None:
        return _site(obj.origin, obj.origin_name)

    def get_responsible(self, obj) -> dict | None:
        return _person(obj.responsible)

    def get_sent_by(self, obj) -> dict | None:
        return _person(obj.sent_by)

    def get_closed_by(self, obj) -> dict | None:
        return _person(obj.closed_by)

    def get_arrival(self, obj) -> str | None:
        return services.arrival_state(obj)

    def get_last_activity(self, obj) -> dict | None:
        return (self.context.get("last") or {}).get(obj.pk)

    def get_counts(self, obj) -> dict:
        names = ("n_devices", "n_parts", "n_open", "n_delivered", "n_missing", "n_damaged")
        if all(hasattr(obj, n) for n in names):
            vals = [getattr(obj, n) for n in names]
        else:
            items = list(obj.items.values_list("kind", "state"))
            vals = [
                sum(1 for k, s in items if k == "device" and s != DeliveryItem.REMOVED),
                sum(1 for k, s in items if k == "part" and s != DeliveryItem.REMOVED),
                sum(1 for _, s in items if s in DeliveryItem.OPEN_STATES),
                sum(1 for _, s in items if s == DeliveryItem.DELIVERED),
                sum(1 for _, s in items if s == DeliveryItem.MISSING),
                sum(1 for _, s in items if s == DeliveryItem.DAMAGED),
            ]
        return dict(zip(("devices", "parts", "open", "delivered", "missing", "damaged"),
                        vals, strict=True))

    def get_can(self, obj) -> dict:
        """What the reader may do. Read from the grants once per page; the
        endpoints check again."""
        rights = self.context.get("rights") or {}

        def side(site_id, verb="change"):
            scope = rights.get(verb, False)
            return site_id is not None and scope is not False and (
                scope is None or site_id in scope)

        sender = side(obj.sender_site_id)
        dest = side(obj.destination_id)
        return {
            "edit": sender and obj.is_open,
            "send": sender and obj.state == Delivery.PREPARING,
            "cancel": sender and obj.state in (Delivery.PREPARING, Delivery.SENT),
            "confirm": dest and obj.state in Delivery.UNDER_WAY,
            "decline": dest and obj.state in Delivery.UNDER_WAY,
            "delete": side(obj.sender_site_id, "delete") and obj.state not in Delivery.UNDER_WAY,
        }


def _rights(user, tenant) -> dict:
    out = {}
    for verb in ("change", "delete"):
        if not rbac.has_action(user, tenant, "delivery", verb):
            out[verb] = False
        else:
            out[verb] = rbac.site_scope(user, tenant, "delivery", verb)
    return out


def _items(request, tenant, d: Delivery) -> dict:
    """The rows, named where the reader may view them; the rest counted."""
    items = list(d.items.select_related("device__device_type", "device__status", "part__status",
                                 "confirmed_by"))
    user = request.user
    devs = access.visible_ids(user, tenant, Device, "device",
                              [i.device_id for i in items if i.device_id])
    parts = access.visible_ids(user, tenant, InventoryItem, "inventoryitem",
                               [i.part_id for i in items if i.part_id])
    # Who may view equipment at the site it was sent from read the names it
    # had then.
    origin_names = d.origin_id is not None and access.in_scope(
        user, tenant, "device", "view", d.origin_id)
    rows, hidden = [], 0
    for i in items:
        obj = i.device if i.device_id else i.part
        live = (i.device_id in devs) if i.device_id else (i.part_id in parts)
        if not live and not origin_names:
            hidden += 1
            continue
        st = obj.status if live and obj is not None and obj.status_id else None
        rows.append({
            "id": str(i.pk), "kind": i.kind, "state": i.state,
            "state_label": i.get_state_display(), "note": i.note,
            "object_id": str(obj.pk) if live and obj is not None else None,
            "name": obj.name if live and obj is not None else i.name,
            "type": (str(obj.device_type) if live and i.device_id and obj.device_type_id
                     else (obj.part_id if live and i.part_id else "")),
            "serial_number": obj.serial_number if live and obj is not None else "",
            "asset_tag": obj.asset_tag if live and obj is not None else "",
            "status": ({"id": str(st.pk), "name": st.name, "color": st.color,
                        "text_color": st.text_color} if st else None),
            # Sent with its own status: confirming leaves the status alone.
            "keeps_status": not (st is not None and st.is_planned),
            "can_change": False,
            "confirmed_by": _person(i.confirmed_by), "confirmed_at": i.confirmed_at,
        })
    # Rows the reader may confirm: changeable at the destination.
    for kind, model, slug in (("device", Device, "device"),
                              ("part", InventoryItem, "inventoryitem")):
        ids = [r["object_id"] for r in rows if r["kind"] == kind and r["object_id"]
               and r["state"] in DeliveryItem.OPEN_STATES]
        if ids and rbac.has_action(user, tenant, slug, "change"):
            mine = {str(p) for p in rbac.restrict_queryset(
                model.objects.filter(pk__in=ids, site_id=d.destination_id), user, tenant,
                slug, "change").values_list("pk", flat=True)}
            for r in rows:
                if r["kind"] == kind and r["object_id"] in mine:
                    r["can_change"] = True
    return {"items": rows, "hidden": hidden}


class DeliveryViewSet(TenantScopedViewSet):
    queryset = Delivery.objects.all()
    serializer_class = DeliverySerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    rbac_action_map = {
        "send_new": "add", "send_one": "view", "cancel": "view", "decline": "view",
        "confirm": "view", "destinations": "view", "card": "view", "card_close": "view",
        "on_the_way": "view", "recipients": "add", "activity": "view",
        # Checked against the sender side in the service.
        "partial_update": "view", "destroy": "view",
    }

    def get_queryset(self):
        qs = super().get_queryset().select_related(
            "origin", "destination", "responsible", "sent_by", "closed_by")
        if self.action != "list":
            return qs
        p = self.request.query_params
        state = p.get("state")
        if state:
            qs = qs.filter(state__in=state.split(","))
        if p.get("open") in ("1", "true"):
            qs = qs.filter(state__in=Delivery.OPEN_STATES)
        if p.get("responsible"):
            qs = qs.filter(people_now().asked("responsible", p["responsible"], self.request.user))
        if p.get("site"):
            qs = qs.filter(Q(origin_id=p["site"]) | Q(destination_id=p["site"]))
        if p.get("device"):
            qs = qs.filter(items__device_id=p["device"],
                           items__state__in=DeliveryItem.OPEN_STATES)
        if p.get("part"):
            qs = qs.filter(items__part_id=p["part"], items__state__in=DeliveryItem.OPEN_STATES)
        search = (p.get("search") or "").strip()
        if search:
            q = (Q(origin_name__icontains=search) | Q(destination_name__icontains=search)
                 | Q(supplier__icontains=search) | Q(carrier__icontains=search)
                 | Q(tracking__icontains=search) | Q(note__icontains=search))
            if search.isdecimal():
                q |= Q(numid=int(search))
            qs = qs.filter(q)
        live = ~Q(items__state=DeliveryItem.REMOVED)
        return qs.annotate(
            n_devices=Count("items", filter=Q(items__kind="device") & live, distinct=True),
            n_parts=Count("items", filter=Q(items__kind="part") & live, distinct=True),
            n_open=Count("items", filter=Q(items__state__in=DeliveryItem.OPEN_STATES),
                         distinct=True),
            n_delivered=Count("items", filter=Q(items__state=DeliveryItem.DELIVERED),
                              distinct=True),
            n_missing=Count("items", filter=Q(items__state=DeliveryItem.MISSING), distinct=True),
            n_damaged=Count("items", filter=Q(items__state=DeliveryItem.DAMAGED), distinct=True),
        ).distinct()

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        tenant = _get_active_tenant(self.request)
        if tenant is not None and self.request.user.is_authenticated:
            ctx["rights"] = _rights(self.request.user, tenant)
        return ctx

    def get_serializer(self, *args, **kwargs):
        ser = super().get_serializer(*args, **kwargs)
        if self.action == "list" and args:
            ser.context["last"] = activity.last_of([d.pk for d in args[0]])
        return ser

    @extend_schema(summary="What happened to a delivery", responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"])
    def activity(self, request, pk=None):
        """``{results: [...]}``, latest first: what was done and by whom, who
        was told and how that went, and the journal notes."""
        d = self.get_object()
        return Response({"results": activity.lines(request, self._tenant_or_403(), d)})

    def create(self, request, *args, **kwargs):
        return Response({"detail": "Use /api/deliveries/send/."},
                        status=http.HTTP_405_METHOD_NOT_ALLOWED)

    def retrieve(self, request, *args, **kwargs):
        d = self.get_object()
        tenant = self._tenant_or_403()
        DeliveryNotice.objects.filter(delivery=d, user=request.user,
                                      seen_at__isnull=True).update(seen_at=timezone.now())
        body = self.get_serializer(d).data
        body.update(_items(request, tenant, d))
        return Response(body)

    def partial_update(self, request, *args, **kwargs):
        d = self.get_object()
        d = services.update(request, self._tenant_or_403(), d.pk, request.data)
        return Response(self.get_serializer(d).data)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"detail": "Use PATCH."}, status=http.HTTP_405_METHOD_NOT_ALLOWED)
        return self.partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        d = self.get_object()
        tenant = self._tenant_or_403()
        if not access.in_scope(request.user, tenant, "delivery", "delete", d.sender_site_id):
            raise PermissionDenied("You may not delete this delivery.")
        if d.state in Delivery.UNDER_WAY:
            raise ValidationError({"detail": "It is on its way. Cancel it first."})
        d.delete()
        return Response(status=http.HTTP_204_NO_CONTENT)

    def _sent(self, result):
        refused = result.pop("refused", False)
        return Response(result, status=http.HTTP_400_BAD_REQUEST if refused else http.HTTP_200_OK)

    @extend_schema(summary="Send equipment to another site", request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["post"], url_path="send")
    def send_new(self, request):
        """``{destination_id, devices, parts, status_id?, expected_on?, carrier?,
        tracking?, note?, responsible_id?, origin_id? | supplier?, prepare?,
        dry_run?}``. All or nothing; a refusal (400) lists per row what is in
        the way."""
        return self._sent(services.send(request, self._tenant_or_403(), request.data))

    @extend_schema(summary="Send a delivery being prepared", request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="send")
    def send_one(self, request, pk=None):
        d = self.get_object()
        return self._sent(services.send(request, self._tenant_or_403(), request.data,
                                        delivery_id=d.pk))

    @extend_schema(summary="Cancel a delivery", request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """``{reason?, dry_run?}``: everything goes back, where it can."""
        d = self.get_object()
        return Response(services.cancel(request, self._tenant_or_403(), d.pk, request.data))

    @extend_schema(summary="Decline a delivery", request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"])
    def decline(self, request, pk=None):
        """``{reason?, dry_run?}``: what is still open goes back."""
        d = self.get_object()
        return Response(services.cancel(request, self._tenant_or_403(), d.pk, request.data,
                                        decline=True))

    @extend_schema(summary="Confirm a delivery", request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        """``{rows: [{id, kind, outcome, serial_number?, asset_tag?, note?}],
        status_id?, part_status_id?}``."""
        d = self.get_object()
        return Response(services.confirm(request, self._tenant_or_403(), d.pk, request.data))

    @extend_schema(summary="Devices on their way, for the lists' truck marker",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"], url_path="on-the-way")
    def on_the_way(self, request):
        """``{device id: {id, numid, from, to, due, late}}`` for every device
        in a delivery on its way that the caller may view, devices included."""
        tenant = self._tenant_or_403()
        user = request.user
        rows = list(DeliveryItem.objects.filter(
            delivery__in=access.visible_deliveries(user, tenant),
            delivery__state__in=Delivery.UNDER_WAY, state__in=DeliveryItem.OPEN_STATES,
            device__isnull=False).select_related("delivery"))
        seen = access.visible_ids(user, tenant, Device, "device", [i.device_id for i in rows])
        return Response({str(i.device_id): services.badge(i.delivery, i)
                         for i in rows if i.device_id in seen})

    @extend_schema(summary="Who may be told about a delivery to a site",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"])
    def recipients(self, request):
        """``{people: [{id, name}], groups: [{id, name}]}`` that may view
        deliveries at ``?site=``: the sender's choice of whom to tell."""
        from . import notify

        tenant = self._tenant_or_403()
        raw = request.query_params.get("site") or ""
        site = (Site.objects.filter(tenant=tenant, pk=raw).first()
                if services._is_uuid(raw) else None)
        if site is None:
            raise ValidationError({"site": "Not a site in this tenant."})
        people, groups = notify.candidates(tenant, site)
        shown = people_now()
        return Response({
            "people": [{"id": u.pk, "name": u.get_full_name() or u.get_username(),
                        "avatar": shown.avatar(u)}
                       for u in people if shown.sees(u.pk)],
            "groups": [{"id": g.pk, "name": g.name} for g in groups],
        })

    @extend_schema(summary="Sites one may send to", responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"])
    def destinations(self, request):
        """Every site of the tenant, by name only; with sending between sites
        off, the sites where the caller may change devices."""
        tenant = self._tenant_or_403()
        user = request.user
        if not (rbac.has_action(user, tenant, "delivery", "add")
                or rbac.has_action(user, tenant, "delivery", "change")):
            raise PermissionDenied("You may not send deliveries.")
        sites = Site.objects.filter(tenant=tenant)
        if not access.sites_may_send(tenant):
            scope = rbac.site_scope(user, tenant, "device", "change")
            if scope is not None:
                sites = sites.filter(pk__in=scope)
        sender = rbac.site_scope(user, tenant, "delivery", "add")
        return Response({
            "results": [{"id": str(pk), "name": name}
                        for pk, name in sites.order_by("name").values_list("pk", "name")],
            # Where the caller may send from; null = anywhere.
            "from": None if sender is None else [str(s) for s in sender],
        })

    @extend_schema(summary="Incoming deliveries not yet seen", responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"])
    def card(self, request):
        """One card for all incoming deliveries the caller was told about and
        has not opened or closed yet."""
        tenant = self._tenant_or_403()
        notices = DeliveryNotice.objects.filter(
            user=request.user, seen_at__isnull=True, delivery__tenant=tenant,
            delivery__state__in=Delivery.UNDER_WAY,
            delivery__in=access.visible_deliveries(request.user, tenant),
        ).select_related("delivery__destination", "delivery__origin")
        deliveries = [n.delivery for n in notices]
        if not deliveries:
            return Response({"deliveries": 0})
        counts = dict(DeliveryItem.objects.filter(
            delivery__in=deliveries, state__in=DeliveryItem.OPEN_STATES,
        ).order_by().values_list("kind").annotate(n=Count("pk")))
        return Response({
            "deliveries": len(deliveries),
            "devices": counts.get("device", 0),
            "parts": counts.get("part", 0),
            "to": sorted({d.to_name for d in deliveries}),
            "first": str(deliveries[0].pk) if len(deliveries) == 1 else None,
        })

    @extend_schema(summary="Close the incoming card", responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["post"], url_path="card/close")
    def card_close(self, request):
        DeliveryNotice.objects.filter(user=request.user, seen_at__isnull=True).update(
            seen_at=timezone.now())
        return Response({"deliveries": 0})


# ─── Who a site tells ────────────────────────────────────────────────────────

class _Contacts(serializers.Serializer):
    users = serializers.ListField(child=serializers.IntegerField(), required=False)
    groups = serializers.ListField(child=serializers.IntegerField(), required=False)
    mailbox = serializers.EmailField(required=False, allow_blank=True)


@extend_schema(summary="Who a site tells about deliveries", request=OpenApiTypes.OBJECT,
               responses={200: OpenApiTypes.OBJECT})
@api_view(["GET", "PUT"])
@permission_classes([permissions.IsAuthenticated])
def site_contacts(request, site_id):
    """GET: the site's own list and how many are told in all. PUT
    ``{users, groups, mailbox}``: needs change on the site."""
    from auth_api.people_api import tenant_groups, tenant_members
    from core.models import SiteSettings

    from . import notify

    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    user = request.user
    site = get_object_or_404(rbac.restrict_queryset(
        Site.objects.filter(tenant=tenant), user, tenant, "site", "view"), pk=site_id)
    may_change = rbac.restrict_queryset(
        Site.objects.filter(pk=site.pk), user, tenant, "site", "change").exists()
    row = SiteSettings.objects.filter(site=site).first()
    if request.method == "PUT":
        if not may_change:
            raise PermissionDenied("You may not change this site.")
        ser = _Contacts(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        row = row or SiteSettings.for_site(site)
        if "users" in data:
            members = tenant_members(tenant, user).filter(pk__in=data["users"])
            if members.count() != len(set(data["users"])):
                raise ValidationError({"users": "Pick people of this tenant."})
            row.delivery_users.set([*members, *(
                u for u in row.delivery_users.all() if not people_now().sees(u.pk))])
        if "groups" in data:
            groups = tenant_groups(tenant, user).filter(pk__in=data["groups"])
            if groups.count() != len(set(data["groups"])):
                raise ValidationError({"groups": "Pick groups of this tenant."})
            row.delivery_groups.set(groups)
        if "mailbox" in data:
            row.delivery_mailbox = data["mailbox"].strip()
            row.save(update_fields=["delivery_mailbox", "updated_at"])
    people = notify.site_people(tenant, site)
    return Response({
        "users": [_person(u) for u in (row.delivery_users.order_by("username") if row else [])],
        "groups": [{"id": g.pk, "name": g.name}
                   for g in (row.delivery_groups.order_by("name") if row else [])],
        "mailbox": row.delivery_mailbox if row else "",
        "told": len(people),
        "can_change": may_change,
    })
