"""``/ws/monitoring/?ip=<id>`` - the live feed for one address's checks.

Sync consumer like presence: authenticate, resolve the tenant from the
session, check the caller may *view* the address (site-scoped, the same row
filter the API uses), join the address's group, register interest. Every
``monitoring.update`` on the group goes straight to the client; a ``ping``
from the page keeps its interest alive.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from asgiref.sync import async_to_sync
from channels.generic.websocket import JsonWebsocketConsumer

from auth_api.socket_auth import StillAllowed

from . import live


class MonitoringLiveConsumer(StillAllowed, JsonWebsocketConsumer):
    group = None

    def connect(self):
        user = self.scope.get("user")
        if user is None or not getattr(user, "is_authenticated", False):
            self.close(code=4401)
            return
        qs = parse_qs(self.scope.get("query_string", b"").decode())
        ip_id = (qs.get("ip", [""])[0]).strip()
        if not ip_id:
            self.close(code=4400)
            return
        from auth_api.permissions import active_tenant

        # The same resolution as the HTTP views - a fresh login has no
        # tenant in its session yet and must not be turned away here.
        tenant = active_tenant(user, self.scope.get("session"))
        if tenant is None:
            self.close(code=4400)
            return
        self.user, self.tenant, self.ip_id = user, tenant, ip_id
        if not self.may():
            self.close(code=4404)
            return
        self.opened()
        self.group = live.group_for(tenant.id, self.ip_id)
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        self.accept()
        live.register_interest(self.ip_id)
        self.send_json({"type": "hello", "ip": self.ip_id})

    def may(self):
        from django.core.exceptions import ValidationError

        from api.models import IPAddress
        from auth_api import rbac

        try:
            return rbac.restrict_queryset(
                IPAddress.objects.filter(tenant=self.tenant, id=self.ip_id), self.user,
                self.tenant, "ipaddress", "view").exists()
        except ValidationError:
            return False  # no id at all

    def receive_json(self, content, **kwargs):
        if content.get("type") == "ping" and self.still_allowed():
            live.register_interest(self.ip_id)

    def disconnect(self, code):
        if self.group:
            async_to_sync(self.channel_layer.group_discard)(self.group, self.channel_name)

    def monitoring_update(self, event):
        if not self.still_allowed():
            return
        self.send_json({"type": "update", "at": event.get("at"), **event["payload"]})
