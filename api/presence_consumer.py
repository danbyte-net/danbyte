"""WebSocket presence consumer - real-time "who else is here".

Layered on top of the same Redis presence store the polling endpoints use
(``core.presence``), so WS and any polling clients see one another. On
connect/disconnect/mode-change it broadcasts to a per-object channel group; each
member then re-reads the (self-excluded) present list and pushes it to its
client. Sync consumer - the presence store is plain (sync) Redis.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from asgiref.sync import async_to_sync
from channels.generic.websocket import JsonWebsocketConsumer

from auth_api.avatars import avatar_for
from auth_api.socket_auth import StillAllowed
from core import presence

VALID_MODES = {"viewing", "editing"}


def _display_name(user) -> str:
    full = (user.get_full_name() or "").strip()
    return full or user.get_username()


class PresenceConsumer(StillAllowed, JsonWebsocketConsumer):
    group = None
    last_sent = None

    def connect(self):
        user = self.scope.get("user")
        if user is None or not getattr(user, "is_authenticated", False):
            self.close(code=4401)
            return
        from auth_api.permissions import active_tenant

        # Resolved like the HTTP views, so a fresh login without a tenant
        # switch yet still gets presence.
        tenant = active_tenant(user, self.scope.get("session"))
        self.tenant_id = str(tenant.id) if tenant else None
        qs = parse_qs(self.scope.get("query_string", b"").decode())
        from .presence_views import presence_slug

        self.object_type = presence_slug(qs.get("object_type", [""])[0])
        self.object_id = (qs.get("object_id", [""])[0]).strip()
        self.mode = qs.get("mode", ["viewing"])[0]
        if self.mode not in VALID_MODES:
            self.mode = "viewing"
        if not (self.tenant_id and self.object_type and self.object_id):
            self.close(code=4400)
            return
        from .presence_views import may_see_presence

        # The same gate as GET /api/presence/: view on the type and on this
        # object in this tenant. Presence carries colleagues' names (#323).
        if not may_see_presence(user, tenant, self.object_type, self.object_id):
            self.close(code=4403)
            return
        self.user = user
        self.tenant = tenant
        self.opened()
        self.group = presence.group_name(self.tenant_id, self.object_type, self.object_id)
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        self.accept()
        self._beat()
        self._broadcast()

    def may(self):
        from .presence_views import may_see_presence

        return may_see_presence(self.user, self.tenant, self.object_type, self.object_id)

    def receive_json(self, content, **kwargs):
        t = content.get("type")
        if not self.still_allowed():
            return
        if t == "mode":
            m = content.get("mode")
            if m in VALID_MODES:
                self.mode = m
            self._beat()
            self._broadcast()
        elif t == "ping":
            self._beat()
            # A page that went without a word (a crash, lost power) tells
            # nobody; its heartbeat just stops.
            self.presence_refresh(None)

    def disconnect(self, code):
        if not self.group:
            return
        try:
            presence.leave(
                self.tenant_id, self.object_type, self.object_id,
                user_id=self.user.id, client=self.channel_name,
            )
        except Exception:  # noqa: BLE001
            pass
        self._broadcast()
        async_to_sync(self.channel_layer.group_discard)(
            self.group, self.channel_name
        )

    # ─── helpers ────────────────────────────────────────────────────────────
    def _beat(self):
        presence.heartbeat(
            self.tenant_id, self.object_type, self.object_id,
            user_id=self.user.id, name=_display_name(self.user), mode=self.mode,
            avatar=avatar_for(self.user), client=self.channel_name,
        )

    def _broadcast(self):
        async_to_sync(self.channel_layer.group_send)(
            self.group, {"type": "presence.refresh"}
        )

    # Group event → push who else is here to this client, as this user may
    # see them.
    def presence_refresh(self, event):
        # Also without a word from the page: this names colleagues (#615).
        if not self.still_allowed():
            return
        from .presence_views import presence_payload

        payload = presence_payload(self.user, self.tenant, self.object_type, self.object_id)
        if payload != self.last_sent:
            self.last_sent = payload
            self.send_json(payload)
